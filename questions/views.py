from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST
from django.views.generic import FormView

from core.utils import paginate
from .forms import AnswerForm, MarkCorrectForm, QuestionForm, VoteForm
from .models import Answer, AnswerLike, Question, QuestionLike, Tag
from .services import generate_centrifugo_token
from .tasks import publish_new_answer_to_centrifugo, send_new_answer_email


@ensure_csrf_cookie
def index(request):
    query = request.GET.get('q', '').strip()
    questions = Question.objects.search(query, request.user) if query else Question.objects.new(request.user)
    page = paginate(questions, request, per_page=10)
    return render(request, 'questions/index.html', {'page': page, 'search_query': query})


@ensure_csrf_cookie
def hot(request):
    questions = Question.objects.best(request.user)
    page = paginate(questions, request, per_page=10)
    return render(request, 'questions/hot.html', {'page': page})


@ensure_csrf_cookie
def tag(request, tag_id):
    tag_obj = get_object_or_404(Tag, pk=tag_id)
    questions = Question.objects.by_tag(tag_obj, request.user)
    page = paginate(questions, request, per_page=10)
    return render(request, 'questions/tag.html', {
        'page': page,
        'tag': tag_obj,
        'tag_name': tag_obj.name,
    })


class AnswerCreateView(LoginRequiredMixin, FormView):
    form_class = AnswerForm
    template_name = 'questions/question.html'

    def dispatch(self, request, *args, **kwargs):
        self.question_obj = get_object_or_404(
            Question.objects.with_user_vote(request.user),
            pk=kwargs['question_id'],
        )
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        self.answer = form.save(question=self.question_obj, author=self.request.user)
        self.question_obj.refresh_from_db(fields=['answers_count'])
        answer_data = {
            'id': self.answer.id,
            'text': self.answer.text,
            'author_username': self.answer.author.username,
            'avatar_url': self.answer.author.profile.get_avatar_url(),
            'rating': self.answer.rating,
            'is_correct': self.answer.is_correct,
            'created_at': self.answer.created_at.strftime('%Y-%m-%d %H:%M'),
            'created_at_iso': self.answer.created_at.isoformat(),
            'answers_count': self.question_obj.answers_count,
        }
        try:
            publish_new_answer_to_centrifugo.delay(self.question_obj.id, answer_data)
            send_new_answer_email.delay(self.question_obj.id, self.answer.id)
        except Exception:
            pass
        return super().form_valid(form)

    def get_success_url(self):
        answers_qs = Answer.objects.for_question(self.question_obj.id)
        ids = list(answers_qs.values_list('id', flat=True))
        index_pos = ids.index(self.answer.id) if self.answer.id in ids else len(ids) - 1
        page_num = (index_pos // 5) + 1
        return f"{self.question_obj.get_absolute_url()}?page={page_num}#answer-{self.answer.id}"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        answers = Answer.objects.for_question(self.question_obj.id, user=self.request.user)
        context.update({
            'question': self.question_obj,
            'page': paginate(answers, self.request, per_page=5),
            'centrifugo_ws_url': settings.CENTRIFUGO_WS_URL,
            'centrifugo_token': generate_centrifugo_token(self.request.user),
        })
        return context


@ensure_csrf_cookie
def question(request, question_id):
    if request.method == 'POST':
        return AnswerCreateView.as_view()(request, question_id=question_id)

    question_obj = get_object_or_404(Question.objects.with_user_vote(request.user), pk=question_id, is_active=True)
    answers = Answer.objects.for_question(question_obj.id, user=request.user)
    page = paginate(answers, request, per_page=5)
    return render(request, 'questions/question.html', {
        'question': question_obj,
        'page': page,
        'form': AnswerForm(),
        'centrifugo_ws_url': settings.CENTRIFUGO_WS_URL,
        'centrifugo_token': generate_centrifugo_token(request.user),
    })


@login_required
def ask(request):
    if request.method == 'POST':
        form = QuestionForm(request.POST)
        if form.is_valid():
            question_obj = form.save(author=request.user)
            return redirect(question_obj.get_absolute_url())
    else:
        form = QuestionForm()

    return render(request, 'questions/ask.html', {'form': form})


def _handle_vote(request, target_model, like_model, target_field):
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'auth_required', 'message': 'Log in to vote.'}, status=401)

    form = VoteForm(request.POST)
    if not form.is_valid():
        return JsonResponse({'error': 'invalid_data', 'errors': form.errors}, status=400)

    target_obj = get_object_or_404(target_model, pk=form.cleaned_data['object_id'])
    val = form.cleaned_data['value']

    like, created = like_model.objects.get_or_create(
        user=request.user,
        **{target_field: target_obj},
        defaults={'value': val},
    )
    if not created:
        like.value = 0 if like.value == val else val
        like.save(update_fields=['value'])

    rating = target_obj.update_rating()
    return JsonResponse({'success': True, 'rating': rating, 'user_vote': like.value})


@require_POST
def vote_question(request):
    return _handle_vote(request, Question, QuestionLike, 'question')


@require_POST
def vote_answer(request):
    return _handle_vote(request, Answer, AnswerLike, 'answer')


@require_POST
def mark_correct(request):
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'auth_required', 'message': 'Log in required.'}, status=401)

    form = MarkCorrectForm(request.POST)
    if not form.is_valid():
        return JsonResponse({'error': 'invalid_data', 'errors': form.errors}, status=400)

    answer_obj = get_object_or_404(
        Answer.objects.select_related('question'),
        pk=form.cleaned_data['answer_id'],
    )

    if answer_obj.question.author != request.user:
        return JsonResponse({
            'error': 'forbidden',
            'message': 'Only question author can select correct answer.',
        }, status=403)

    answer_obj.is_correct = not answer_obj.is_correct
    answer_obj.save(update_fields=['is_correct'])

    return JsonResponse({'success': True, 'is_correct': answer_obj.is_correct})


@require_GET
def search_suggestions(request):
    query = request.GET.get('q', '').strip()
    if len(query) < 2:
        return JsonResponse({'results': []})

    questions = Question.objects.search(query)[:8]
    results = [
        {
            'id': q.id,
            'title': q.title,
            'url': q.get_absolute_url(),
            'answers_count': q.answers_count,
            'rating': q.rating,
        }
        for q in questions
    ]
    return JsonResponse({'results': results})
