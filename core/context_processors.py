from django.conf import settings

from questions.services import get_best_members, get_popular_tags


def build_version(request):
    return {'BUILD_VERSION': settings.BUILD_VERSION}


def sidebar(request):
    try:
        popular_tags = get_popular_tags()
    except Exception:
        popular_tags = []

    try:
        best_members = get_best_members()
    except Exception:
        best_members = []

    return {
        'popular_tags': popular_tags,
        'best_members': best_members,
    }
