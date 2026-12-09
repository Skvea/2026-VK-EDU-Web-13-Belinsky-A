from questions.services import get_best_members, get_popular_tags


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
