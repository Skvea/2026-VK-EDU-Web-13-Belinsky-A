import re

from django.contrib.auth.models import User
from django.contrib.postgres.indexes import GinIndex
from django.contrib.postgres.search import SearchQuery, SearchRank, SearchVector
from django.db import models
from django.db.models import OuterRef, Subquery
from django.db.models.functions import Coalesce
from django.urls import reverse


class BaseModel(models.Model):
    is_active = models.BooleanField(
        default=True,
        db_index=True,
        verbose_name='Активен',
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
        db_index=True,
        verbose_name='Дата создания',
    )
    updated_at = models.DateTimeField(
        auto_now=True,
        verbose_name='Дата обновления',
    )

    class Meta:
        abstract = True


class TagManager(models.Manager):
    def popular(self):
        return self.annotate(
            questions_count=models.Count('questions', filter=models.Q(questions__is_active=True))
        ).order_by('-questions_count', 'name')


class Tag(models.Model):
    name = models.CharField(
        max_length=50,
        unique=True,
        db_index=True,
        verbose_name='Название',
    )

    objects = TagManager()

    class Meta:
        verbose_name = 'Тег'
        verbose_name_plural = 'Теги'
        ordering = ['name']

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse('tag', kwargs={'tag_id': self.id})


class QuestionManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().select_related('author', 'author__profile')

    def with_user_vote(self, user=None):
        qs = self.get_queryset().filter(is_active=True)
        if user and user.is_authenticated:
            vote_subquery = QuestionLike.objects.filter(
                question=OuterRef('pk'),
                user=user,
                is_active=True,
            ).values('value')[:1]
            qs = qs.annotate(user_vote=Coalesce(Subquery(vote_subquery), 0))
        return qs

    def new(self, user=None):
        return self.with_user_vote(user).prefetch_related('tags').order_by('-created_at')

    def best(self, user=None):
        return self.with_user_vote(user).prefetch_related('tags').order_by('-rating', '-created_at')

    def by_tag(self, tag, user=None):
        lookup = {'tags__name': tag} if isinstance(tag, str) else {'tags': tag}
        return self.with_user_vote(user).filter(**lookup).prefetch_related('tags').order_by('-created_at')

    def search(self, query_text, user=None):
        words = re.findall(r'\w+', query_text or '')
        if not words:
            return self.none()
        ts_query_str = ' & '.join(f'{word}:*' for word in words)
        vector = SearchVector('title', 'text', config='english')
        search_query = SearchQuery(ts_query_str, config='english', search_type='raw')
        return (
            self.with_user_vote(user)
            .annotate(search=vector, rank=SearchRank(vector, search_query))
            .filter(search=search_query)
            .prefetch_related('tags')
            .order_by('-rank', '-created_at')
        )


class Question(BaseModel):
    title = models.CharField(
        max_length=255,
        verbose_name='Заголовок',
    )
    text = models.TextField(
        max_length=5000,
        verbose_name='Текст вопроса',
    )
    author = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='questions',
        verbose_name='Автор',
    )
    tags = models.ManyToManyField(
        Tag,
        related_name='questions',
        blank=True,
        verbose_name='Теги',
    )
    rating = models.IntegerField(
        default=0,
        db_index=True,
        verbose_name='Рейтинг',
    )
    answers_count = models.IntegerField(
        default=0,
        db_index=True,
        verbose_name='Количество ответов',
    )

    objects = QuestionManager()

    class Meta:
        verbose_name = 'Вопрос'
        verbose_name_plural = 'Вопросы'
        ordering = ['-created_at']
        indexes = [
            GinIndex(SearchVector('title', 'text', config='english'), name='question_search_gin_idx'),
        ]

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse('question', kwargs={'question_id': self.id})

    @property
    def created(self):
        return self.created_at

    def update_rating(self):
        total = self.likes.filter(is_active=True).aggregate(total=models.Sum('value'))['total'] or 0
        self.rating = total
        self.save(update_fields=['rating'])
        return total

    def update_answers_count(self):
        cnt = self.answers.filter(is_active=True).count()
        self.answers_count = cnt
        self.save(update_fields=['answers_count'])
        return cnt


class AnswerManager(models.Manager):
    def for_question(self, question_id, user=None):
        qs = self.get_queryset().filter(
            question_id=question_id,
            is_active=True,
        ).select_related('author', 'author__profile').order_by('-is_correct', '-rating', 'created_at')
        if user and user.is_authenticated:
            vote_subquery = AnswerLike.objects.filter(
                answer=OuterRef('pk'),
                user=user,
            ).values('value')[:1]
            qs = qs.annotate(user_vote=Coalesce(Subquery(vote_subquery), 0))
        return qs


class Answer(BaseModel):
    question = models.ForeignKey(
        Question,
        on_delete=models.CASCADE,
        related_name='answers',
        verbose_name='Вопрос',
    )
    author = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='answers',
        verbose_name='Автор',
    )
    text = models.TextField(
        max_length=2000,
        verbose_name='Текст ответа',
    )
    is_correct = models.BooleanField(
        default=False,
        db_index=True,
        verbose_name='Правильный ответ',
    )
    rating = models.IntegerField(
        default=0,
        db_index=True,
        verbose_name='Рейтинг',
    )

    objects = AnswerManager()

    class Meta:
        verbose_name = 'Ответ'
        verbose_name_plural = 'Ответы'
        ordering = ['-is_correct', '-rating', 'created_at']

    def __str__(self):
        return f'Ответ #{self.id} к вопросу "{self.question.title[:30]}"'

    @property
    def created(self):
        return self.created_at

    def update_rating(self):
        total = self.likes.filter(is_active=True).aggregate(total=models.Sum('value'))['total'] or 0
        self.rating = total
        self.save(update_fields=['rating'])
        return total


class QuestionLike(BaseModel):
    LIKE_CHOICES = (
        (1, 'Лайк'),
        (0, 'Нет оценки'),
        (-1, 'Дизлайк'),
    )

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='question_likes',
        verbose_name='Пользователь',
    )
    question = models.ForeignKey(
        Question,
        on_delete=models.CASCADE,
        related_name='likes',
        verbose_name='Вопрос',
    )
    value = models.SmallIntegerField(
        default=0,
        choices=LIKE_CHOICES,
        verbose_name='Оценка',
    )

    class Meta:
        verbose_name = 'Лайк вопроса'
        verbose_name_plural = 'Лайки вопросов'
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'question'],
                condition=models.Q(is_active=True),
                name='unique_question_like',
            ),
        ]

    def __str__(self):
        if self.value > 0:
            verb = 'Лайк'
        elif self.value < 0:
            verb = 'Дизлайк'
        else:
            verb = 'Снята оценка'
        return f'{verb} от {self.user.username} к вопросу #{self.question_id}'


class AnswerLike(BaseModel):
    LIKE_CHOICES = (
        (1, 'Лайк'),
        (0, 'Нет оценки'),
        (-1, 'Дизлайк'),
    )

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='answer_likes',
        verbose_name='Пользователь',
    )
    answer = models.ForeignKey(
        Answer,
        on_delete=models.CASCADE,
        related_name='likes',
        verbose_name='Ответ',
    )
    value = models.SmallIntegerField(
        default=0,
        choices=LIKE_CHOICES,
        verbose_name='Оценка',
    )

    class Meta:
        verbose_name = 'Лайк ответа'
        verbose_name_plural = 'Лайки ответов'
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'answer'],
                condition=models.Q(is_active=True),
                name='unique_answer_like',
            ),
        ]

    def __str__(self):
        if self.value > 0:
            verb = 'Лайк'
        elif self.value < 0:
            verb = 'Дизлайк'
        else:
            verb = 'Снята оценка'
        return f'{verb} от {self.user.username} к ответу #{self.answer_id}'
