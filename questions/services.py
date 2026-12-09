from collections import defaultdict
from datetime import timedelta
import time

import jwt
from django.conf import settings
from django.core.cache import cache
from django.db.models import Count, Sum
from django.utils import timezone

from core.models import Profile
from .models import Answer, Question, Tag

POPULAR_TAGS_CACHE_KEY = 'popular_tags'
BEST_MEMBERS_CACHE_KEY = 'best_members'
CACHE_TTL_SECONDS = 60 * 10


def compute_popular_tags():
    three_months_ago = timezone.now() - timedelta(days=90)
    tags = list(
        Tag.objects.filter(questions__created_at__gte=three_months_ago)
        .annotate(recent_count=Count('questions'))
        .order_by('-recent_count', 'name')[:10]
    )
    if not tags:
        tags = list(Tag.objects.popular()[:10])
    return [{'name': tag.name, 'get_absolute_url': tag.get_absolute_url()} for tag in tags]


def compute_best_members():
    week_ago = timezone.now() - timedelta(days=7)
    scores = defaultdict(int)

    for row in Question.objects.filter(created_at__gte=week_ago).values('author_id').annotate(total=Sum('rating')):
        scores[row['author_id']] += row['total'] or 0

    for row in Answer.objects.filter(created_at__gte=week_ago).values('author_id').annotate(total=Sum('rating')):
        scores[row['author_id']] += row['total'] or 0

    if scores:
        top_user_ids = [uid for uid, _ in sorted(scores.items(), key=lambda x: x[1], reverse=True)[:10]]
        profiles_map = {
            p.user_id: p
            for p in Profile.objects.select_related('user').filter(user_id__in=top_user_ids)
        }
        profiles = [profiles_map[uid] for uid in top_user_ids if uid in profiles_map]
    else:
        profiles = list(Profile.objects.select_related('user').order_by('-id')[:10])

    return [{'display_name': p.display_name} for p in profiles]


def get_popular_tags(force_refresh=False):
    if not force_refresh:
        try:
            cached = cache.get(POPULAR_TAGS_CACHE_KEY)
            if cached is not None:
                return cached
        except Exception:
            pass

    data = compute_popular_tags()
    try:
        cache.set(POPULAR_TAGS_CACHE_KEY, data, timeout=CACHE_TTL_SECONDS)
    except Exception:
        pass
    return data


def get_best_members(force_refresh=False):
    if not force_refresh:
        try:
            cached = cache.get(BEST_MEMBERS_CACHE_KEY)
            if cached is not None:
                return cached
        except Exception:
            pass

    data = compute_best_members()
    try:
        cache.set(BEST_MEMBERS_CACHE_KEY, data, timeout=CACHE_TTL_SECONDS)
    except Exception:
        pass
    return data


def generate_centrifugo_token(user):
    sub = str(user.id) if user and user.is_authenticated else ''
    payload = {
        'sub': sub,
        'exp': int(time.time()) + 3600,
    }
    return jwt.encode(payload, settings.CENTRIFUGO_TOKEN_HMAC_SECRET, algorithm='HS256')
