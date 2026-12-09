function getCookie(name) {
    let cookieValue = null;
    if (document.cookie && document.cookie !== '') {
        const cookies = document.cookie.split(';');
        for (let i = 0; i < cookies.length; i++) {
            const cookie = cookies[i].trim();
            if (cookie.substring(0, name.length + 1) === (name + '=')) {
                cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
                break;
            }
        }
    }
    return cookieValue;
}

function handleApiResponse(response, defaultErrorMessage) {
    return response.text().then(function (text) {
        let data = null;
        if (text) {
            try {
                data = JSON.parse(text);
            } catch (e) {
                data = null;
            }
        }
        if (!response.ok) {
            const message = (data && data.message)
                ? data.message
                : (defaultErrorMessage + ' (HTTP ' + response.status + ')');
            alert(message);
            return null;
        }
        return data;
    });
}

function buildAnswerElement(data, isAuthenticated, isAuthor) {
    const article = document.createElement('article');
    article.className = 'question answer';
    article.id = 'answer-' + data.id;

    const leftCol = document.createElement('div');
    leftCol.className = 'question-avatar-and-likes';

    const avatar = document.createElement('img');
    avatar.className = 'avatar';
    avatar.src = data.avatar_url || '/static/core/img/avatar-default.png';
    avatar.alt = data.author_username || '';
    leftCol.appendChild(avatar);

    const likesCommon = document.createElement('div');
    likesCommon.className = 'likes-common';

    const btnsWrap = document.createElement('div');
    btnsWrap.className = 'updown-buttons';

    [
        { value: '1', label: 'Upvote', symbol: '▲' },
        { value: '-1', label: 'Downvote', symbol: '▼' },
    ].forEach(function (cfg) {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'updown-button js-vote-btn';
        btn.dataset.type = 'answer';
        btn.dataset.id = String(data.id);
        btn.dataset.value = cfg.value;
        btn.setAttribute('aria-label', cfg.label);
        btn.setAttribute('aria-pressed', 'false');
        if (!isAuthenticated) {
            btn.disabled = true;
            btn.title = 'Log in to vote';
        }
        btn.textContent = cfg.symbol;
        btnsWrap.appendChild(btn);
    });

    const counter = document.createElement('span');
    counter.className = 'likes-count';
    counter.id = 'answer-rating-' + data.id;
    counter.textContent = String(data.rating || 0);

    likesCommon.appendChild(btnsWrap);
    likesCommon.appendChild(counter);
    leftCol.appendChild(likesCommon);

    const bodyCol = document.createElement('div');
    bodyCol.className = 'question-text';

    const textP = document.createElement('p');
    textP.textContent = data.text || '';
    bodyCol.appendChild(textP);

    const metaP = document.createElement('p');
    metaP.className = 'meta';
    metaP.appendChild(document.createTextNode('Answered '));
    const timeEl = document.createElement('time');
    timeEl.setAttribute('datetime', data.created_at_iso || '');
    timeEl.textContent = data.created_at || '';
    metaP.appendChild(timeEl);
    bodyCol.appendChild(metaP);

    const correctLabel = document.createElement('label');
    correctLabel.className = 'correct';
    const checkbox = document.createElement('input');
    checkbox.type = 'checkbox';
    checkbox.checked = Boolean(data.is_correct);
    if (isAuthor) {
        checkbox.className = 'js-correct-checkbox';
        checkbox.dataset.answerId = String(data.id);
    } else {
        checkbox.disabled = true;
        checkbox.title = 'Only the question author can mark the correct answer';
    }
    correctLabel.appendChild(checkbox);
    correctLabel.appendChild(document.createTextNode(' Correct!'));
    bodyCol.appendChild(correctLabel);

    article.appendChild(leftCol);
    article.appendChild(bodyCol);
    return article;
}

function initSearchSuggestions() {
    const input = document.getElementById('search-input');
    const dropdown = document.getElementById('search-suggestions');
    if (!input || !dropdown) return;

    let debounceTimer = null;
    let lastQuery = '';

    function hideSuggestions() {
        dropdown.hidden = true;
        dropdown.innerHTML = '';
    }

    input.addEventListener('input', function () {
        const query = input.value.trim();
        if (debounceTimer) {
            clearTimeout(debounceTimer);
        }
        if (query.length < 2) {
            lastQuery = '';
            hideSuggestions();
            return;
        }
        debounceTimer = setTimeout(function () {
            if (query === lastQuery) return;
            lastQuery = query;
            fetch('/api/search/?q=' + encodeURIComponent(query), {
                headers: { 'X-Requested-With': 'XMLHttpRequest' },
            })
            .then(function (response) {
                return response.ok ? response.json() : null;
            })
            .then(function (data) {
                if (!data || !Array.isArray(data.results) || input.value.trim() !== query) {
                    return;
                }
                dropdown.innerHTML = '';
                if (data.results.length === 0) {
                    const empty = document.createElement('div');
                    empty.className = 'search-suggestion-empty';
                    empty.textContent = 'No matching questions found.';
                    dropdown.appendChild(empty);
                } else {
                    data.results.forEach(function (item) {
                        const link = document.createElement('a');
                        link.className = 'search-suggestion-item';
                        link.href = item.url;

                        const titleSpan = document.createElement('span');
                        titleSpan.className = 'search-suggestion-title';
                        titleSpan.textContent = item.title;

                        const metaSpan = document.createElement('span');
                        metaSpan.className = 'search-suggestion-meta';
                        metaSpan.textContent = item.answers_count + ' ans · ' + item.rating + ' pts';

                        link.appendChild(titleSpan);
                        link.appendChild(metaSpan);
                        dropdown.appendChild(link);
                    });
                }
                dropdown.hidden = false;
            })
            .catch(function () {
                hideSuggestions();
            });
        }, 300);
    });

    document.addEventListener('click', function (e) {
        if (!dropdown.contains(e.target) && e.target !== input) {
            hideSuggestions();
        }
    });
}

function initCentrifugo() {
    const answersList = document.getElementById('answers-list');
    if (!answersList || typeof Centrifuge === 'undefined') return;

    const wsUrl = answersList.dataset.centrifugoUrl;
    const token = answersList.dataset.centrifugoToken;
    const questionId = answersList.dataset.questionId;
    if (!wsUrl || !token || !questionId) return;

    const currentPage = parseInt(answersList.dataset.currentPage || '1', 10);
    const isAuthenticated = answersList.dataset.isAuthenticated === 'true';
    const isAuthor = answersList.dataset.isAuthor === 'true';

    const centrifuge = new Centrifuge(wsUrl, { token: token });
    const sub = centrifuge.newSubscription('question:' + questionId);

    sub.on('publication', function (ctx) {
        const data = ctx.data;
        if (!data || !data.id) return;
        if (document.getElementById('answer-' + data.id)) return;

        const answersCountEl = document.getElementById('answers-count');
        if (answersCountEl && typeof data.answers_count !== 'undefined') {
            answersCountEl.textContent = String(data.answers_count);
        }

        if (currentPage !== 1) {
            alert('A new answer was posted: ' + (data.text || ''));
            return;
        }

        const emptyState = document.getElementById('answers-empty-state');
        if (emptyState) {
            emptyState.remove();
        }

        const el = buildAnswerElement(data, isAuthenticated, isAuthor);
        answersList.appendChild(el);
    });

    sub.subscribe();
    centrifuge.connect();
}

document.addEventListener('DOMContentLoaded', function () {
    const csrftoken = getCookie('csrftoken');

    document.addEventListener('click', function (e) {
        const button = e.target.closest('.js-vote-btn');
        if (!button) return;
        e.preventDefault();

        const type = button.dataset.type;
        const objectId = button.dataset.id;
        const val = button.dataset.value;
        const url = type === 'question' ? '/api/vote/question/' : '/api/vote/answer/';

        fetch(url, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/x-www-form-urlencoded',
                'X-CSRFToken': csrftoken,
                'X-Requested-With': 'XMLHttpRequest',
            },
            body: new URLSearchParams({
                'object_id': objectId,
                'value': val,
            }),
        })
        .then(function (response) {
            if (response.status === 401) {
                alert('Please log in to vote.');
                window.location.href = '/login/?next=' + encodeURIComponent(window.location.pathname);
                return null;
            }
            return handleApiResponse(response, 'Error recording vote.');
        })
        .then(function (data) {
            if (!data || !data.success) return;
            const counter = document.getElementById(type + '-rating-' + objectId);
            if (counter) {
                counter.textContent = data.rating;
            }
            const isUp = (data.user_vote === 1);
            const isDown = (data.user_vote === -1);
            const allUpBtns = document.querySelectorAll('.js-vote-btn[data-type="' + type + '"][data-id="' + objectId + '"][data-value="1"]');
            const allDownBtns = document.querySelectorAll('.js-vote-btn[data-type="' + type + '"][data-id="' + objectId + '"][data-value="-1"]');
            allUpBtns.forEach(function (btn) {
                btn.classList.toggle('active', isUp);
                btn.setAttribute('aria-pressed', isUp ? 'true' : 'false');
            });
            allDownBtns.forEach(function (btn) {
                btn.classList.toggle('active', isDown);
                btn.setAttribute('aria-pressed', isDown ? 'true' : 'false');
            });
        })
        .catch(function () {
            alert('Network error while recording vote.');
        });
    });

    document.addEventListener('change', function (e) {
        const checkbox = e.target.closest('.js-correct-checkbox');
        if (!checkbox) return;

        const answerId = checkbox.dataset.answerId;

        fetch('/api/answer/correct/', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/x-www-form-urlencoded',
                'X-CSRFToken': csrftoken,
                'X-Requested-With': 'XMLHttpRequest',
            },
            body: new URLSearchParams({
                'answer_id': answerId,
            }),
        })
        .then(function (response) {
            if (response.status === 401) {
                alert('Please log in to mark the correct answer.');
                checkbox.checked = !checkbox.checked;
                window.location.href = '/login/?next=' + encodeURIComponent(window.location.pathname);
                return null;
            }
            if (!response.ok) {
                checkbox.checked = !checkbox.checked;
            }
            return handleApiResponse(response, 'Failed to update correct answer status.');
        })
        .then(function (data) {
            if (!data || !data.success) return;
            checkbox.checked = data.is_correct;
        })
        .catch(function () {
            checkbox.checked = !checkbox.checked;
            alert('Network error while updating correct answer status.');
        });
    });

    initSearchSuggestions();
    initCentrifugo();

    if (window.location.hash) {
        try {
            const target = document.querySelector(window.location.hash);
            if (target) {
                setTimeout(function () {
                    target.scrollIntoView({ behavior: 'smooth', block: 'center' });
                }, 100);
            }
        } catch (e) {
        }
    }
});
