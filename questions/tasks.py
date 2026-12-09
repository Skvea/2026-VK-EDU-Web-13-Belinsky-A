import requests
from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail

from .models import Answer, Question
from .services import get_best_members, get_popular_tags


@shared_task
def update_popular_tags_cache():
    return len(get_popular_tags(force_refresh=True))


@shared_task
def update_best_members_cache():
    return len(get_best_members(force_refresh=True))


@shared_task
def publish_new_answer_to_centrifugo(question_id, answer_data):
    payload = {
        'method': 'publish',
        'params': {
            'channel': f'question:{question_id}',
            'data': answer_data,
        },
    }
    headers = {
        'Content-Type': 'application/json',
        'X-API-Key': settings.CENTRIFUGO_API_KEY,
    }
    response = requests.post(
        settings.CENTRIFUGO_API_URL,
        json=payload,
        headers=headers,
        timeout=5,
    )
    response.raise_for_status()
    return response.json()


@shared_task
def send_new_answer_email(question_id, answer_id):
    question_obj = Question.objects.select_related('author').filter(pk=question_id).first()
    answer_obj = Answer.objects.select_related('author', 'author__profile').filter(pk=answer_id).first()
    if not question_obj or not answer_obj:
        return False

    recipient_email = question_obj.author.email
    if not recipient_email:
        return False

    author_name = answer_obj.author.profile.display_name
    subject = f'New answer to your question: {question_obj.title}'
    message = (
        f'Hello, {question_obj.author.username}!\n\n'
        f'{author_name} answered your question "{question_obj.title}":\n\n'
        f'{answer_obj.text}\n\n'
        f'View the answer: http://localhost:8000{question_obj.get_absolute_url()}#answer-{answer_obj.id}\n'
    )
    send_mail(
        subject=subject,
        message=message,
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[recipient_email],
        fail_silently=False,
    )
    return True
