import json
import re
from datetime import datetime
from html import escape
from urllib.parse import urlencode

from calibre.ebooks.metadata.book.base import Metadata
from calibre.utils.date import utc_tz
from calibre.utils.localization import canonicalize_lang


API = 'https://api.fantlab.ru'
SITE = 'https://fantlab.ru'
MAX_RESULTS = 10


def _json(plugin, path, timeout, log):
    url = API + path
    log.info('FantLab request: %s' % url)
    response = plugin.browser.open_novisit(url, timeout=timeout)
    raw = response.read()
    if isinstance(raw, bytes):
        raw = raw.decode('utf-8', 'replace')
    return json.loads(raw)


def _clean(value):
    if value is None:
        return ''
    text = str(value)
    text = re.sub(r'\[(?:/?(?:autor|art|work|edition|series|publisher|translator|person|url)[^\]]*)\]', '', text, flags=re.I)
    text = re.sub(r'<a\b[^>]*>(.*?)</a>', r'\1', text, flags=re.I | re.S)
    text = re.sub(r'<[^>]+>', '', text)
    return re.sub(r'\s+', ' ', text).strip()



def _list(value):
    return value if isinstance(value, list) else []


def _int(value, default=None):
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _image_url(value):
    value = _clean(value)
    if not value:
        return None
    if value.startswith('//'):
        return 'https:' + value
    if value.startswith('/'):
        return SITE + value
    if not value.startswith(('http://', 'https://')):
        return 'https://' + value
    return value


def _authors_from_work(work):
    answer = []
    for item in _list(work.get('authors')):
        if not isinstance(item, dict):
            continue
        name = _clean(item.get('name') or item.get('name_orig'))
        if name:
            answer.append(name)
    return answer


def _authors_from_search(item):
    raw = _clean(item.get('all_autor_rusname') or item.get('all_autor_name'))
    if not raw:
        raw = _clean(item.get('autor1_rusname'))
    return [x.strip() for x in re.split(r'\s*(?:,|;| и )\s*', raw) if x.strip()]


def _extract_names(node, output, depth=0):
    if depth > 8 or node is None:
        return
    if isinstance(node, dict):
        for key, value in node.items():
            low = str(key).lower()
            if low in ('name', 'title', 'label', 'genre', 'genre_name', 'type_name'):
                name = _clean(value)
                if name and len(name) <= 80:
                    output.append(name)
            else:
                _extract_names(value, output, depth + 1)
    elif isinstance(node, list):
        for value in node:
            _extract_names(value, output, depth + 1)


def _tags_from_work(work):
    # Calibre tags should remain useful and compact. FantLab's classificatory
    # tree contains category headings such as "Жанры/поджанры" and
    # "Общие характеристики", which are not useful as book tags.
    work_type = _clean(work.get('work_type'))
    return [work_type] if work_type else []


def _series_from_work(work):
    parents = work.get('parents')
    if isinstance(parents, dict):
        candidates = []
        for value in parents.values():
            if isinstance(value, list):
                candidates.extend(value)
            elif isinstance(value, dict):
                candidates.append(value)
    else:
        candidates = _list(parents)

    for item in candidates:
        if not isinstance(item, dict):
            continue
        name = _clean(
            item.get('name') or item.get('work_name') or
            item.get('parent_name') or item.get('title')
        )
        if not name:
            continue
        index = _int(
            item.get('number') or item.get('num') or item.get('order') or
            item.get('position') or item.get('work_number'),
            1
        )
        return name, float(index or 1)
    return None, None


def _edition_metadata(edition):
    publishers = []
    creators = edition.get('creators') or {}
    for item in _list(creators.get('publishers')):
        if isinstance(item, dict):
            name = _clean(item.get('name'))
            if name:
                publishers.append(name)

    series = None
    for item in _list(edition.get('series')):
        if isinstance(item, dict):
            series = _clean(item.get('name'))
            if series:
                break

    isbns = [_clean(x) for x in _list(edition.get('isbns')) if _clean(x)]
    return {
        'publisher': ', '.join(publishers),
        'year': _int(edition.get('year')),
        'language': _clean(edition.get('lang_code') or edition.get('lang')),
        'series': series,
        'isbns': isbns,
        'cover': _image_url(edition.get('image')),
        'description': _clean(edition.get('description')),
    }


def _pubdate(year):
    if not year:
        return None
    try:
        return datetime(int(year), 1, 1, tzinfo=utc_tz)
    except Exception:
        return None


def _comments(work, edition=None):
    description = _clean(work.get('work_description'))
    notes = _clean(work.get('work_notes'))
    parts = []
    if description:
        parts.append('<p>%s</p>' % escape(description))
    if notes:
        parts.append('<p><b>Примечание FantLab:</b> %s</p>' % escape(notes))

    rating = work.get('rating') or {}
    score = rating.get('rating') or work.get('val_midmark_by_weight')
    voters = rating.get('voters') or work.get('val_voters')
    if score:
        rating_text = 'Рейтинг FantLab: %s' % escape(str(score))
        if voters:
            rating_text += ' (%s оценок)' % escape(str(voters))
        parts.append('<p>%s</p>' % rating_text)

    if edition:
        description = _clean(edition.get('description'))
        if description and description != _clean(work.get('work_description')):
            parts.append('<p><b>Описание издания:</b> %s</p>' % escape(description))

    wid = work.get('work_id')
    if wid:
        parts.append('<p><a href="%s/work%s">Страница произведения на FantLab</a></p>' % (SITE, wid))
    return '\n'.join(parts)


def _make_metadata(plugin, work, edition, relevance, log):
    title = _clean(work.get('work_name') or work.get('rusname') or work.get('name'))
    authors = _authors_from_work(work)
    if not title or not authors:
        return None

    mi = Metadata(title, authors)
    mi.languages = []

    work_id = str(work.get('work_id'))
    mi.set_identifier('fantlab', 'work:' + work_id)

    mi.comments = _comments(work, edition)
    mi.tags = _tags_from_work(work)



    year = _int(work.get('work_year'))
    cover = _image_url(work.get('image'))

    series, series_index = _series_from_work(work)
    edition_data = {}
    if edition:
        edition_data = _edition_metadata(edition)
        if edition_data['publisher']:
            mi.publisher = edition_data['publisher']
        if edition_data['year']:
            year = edition_data['year']

        edition_language = edition_data.get('language')
        if edition_language:
            canonical = canonicalize_lang(edition_language)
            if canonical:
                mi.languages = [canonical]

        if edition_data['isbns']:
            mi.isbn = edition_data['isbns'][0]
        if edition_data['cover']:
            cover = edition_data['cover']

    # Цикл произведения важнее издательской книжной серии.
    if not series and edition_data.get('series'):
        series = edition_data['series']
        series_index = 1.0

    if series:
        mi.series = series
        mi.series_index = series_index or 1.0

    mi.pubdate = _pubdate(year)
    mi.source_relevance = relevance

    if cover:
        plugin.cache_identifier_to_cover_url('work:' + work_id, cover)

    plugin.clean_downloaded_metadata(mi)
    if not edition:
        mi.languages = []
    return mi


def _search_works(plugin, title, authors, timeout, log):
    tokens = []
    if title:
        tokens.extend(plugin.get_title_tokens(title, strip_subtitle=True))
    if authors:
        tokens.extend(plugin.get_author_tokens(authors, only_first_author=True))
    query = ' '.join(tokens).strip() or (title or '')
    if not query:
        return []
    path = '/search-works?' + urlencode({
        'q': query,
        'page': 1,
        'onlymatches': 1,
    })
    data = _json(plugin, path, timeout, log)
    return data if isinstance(data, list) else data.get('matches', [])


def _search_editions(plugin, isbn, title, timeout, log):
    query = isbn or title
    if not query:
        return []
    path = '/search-editions?' + urlencode({
        'q': query,
        'page': 1,
        'onlymatches': 1,
    })
    data = _json(plugin, path, timeout, log)
    return data if isinstance(data, list) else data.get('matches', [])


def identify(plugin, log, result_queue, abort, title, authors, identifiers, timeout):
    try:
        direct = str(identifiers.get('fantlab') or '')
        edition_candidates = []

        if direct.startswith('work:'):
            work_ids = [direct.split(':', 1)[1]]
        elif direct.startswith('edition:'):
            edition_id = direct.split(':', 1)[1]
            edition_candidates = [{'edition_id': edition_id}]
            work_ids = []
        else:
            isbn = identifiers.get('isbn')
            edition_candidates = _search_editions(plugin, isbn, title, timeout, log) if isbn else []
            work_ids = []

        # ISBN сначала ищется среди конкретных русских изданий.
        for candidate in edition_candidates[:MAX_RESULTS]:
            if abort.is_set():
                return
            edition_id = candidate.get('edition_id')
            if not edition_id:
                continue
            try:
                edition = _json(plugin, '/edition/%s' % edition_id, timeout, log)
                work_id = edition.get('edition_work_id')
                if not work_id:
                    # Для обычных изданий API иногда не возвращает прямой work_id.
                    # В таком случае повторяем поиск произведения по названию издания.
                    name = _clean(edition.get('edition_name') or candidate.get('name') or title)
                    matches = _search_works(plugin, name, authors, timeout, log)
                    work_id = matches[0].get('work_id') if matches else None
                if not work_id:
                    continue
                work = _json(plugin, '/work/%s/extended' % work_id, timeout, log)
                mi = _make_metadata(plugin, work, edition, 0, log)
                if mi:
                    if edition.get('isbns'):
                        mi.set_identifier('fantlab', 'edition:' + str(edition_id))
                    result_queue.put(mi)
                    return
            except Exception:
                log.exception('FantLab: не удалось обработать издание %s' % edition_id)

        if not work_ids:
            matches = _search_works(plugin, title, authors, timeout, log)
            work_ids = [x.get('work_id') for x in matches[:MAX_RESULTS] if x.get('work_id')]

        for relevance, work_id in enumerate(work_ids[:MAX_RESULTS]):
            if abort.is_set():
                return
            try:
                work = _json(plugin, '/work/%s/extended' % work_id, timeout, log)
                mi = _make_metadata(plugin, work, None, relevance, log)
                if mi:
                    result_queue.put(mi)
            except Exception:
                log.exception('FantLab: не удалось обработать произведение %s' % work_id)

    except Exception:
        log.exception('FantLab metadata identify failed')



def _work_id_from_fantlab_identifier(plugin, value, title, authors, timeout, log):
    value = str(value or '')

    if value.startswith('work:'):
        return value.split(':', 1)[1]

    if value.startswith('edition:'):
        edition_id = value.split(':', 1)[1]
        edition = _json(plugin, '/edition/%s' % edition_id, timeout, log)

        work_id = edition.get('edition_work_id')
        if work_id:
            return str(work_id)

        # Some edition responses do not expose edition_work_id.
        # Resolve the work by the edition title, then fall back to the
        # original title supplied by calibre.
        edition_title = _clean(
            edition.get('edition_name') or
            edition.get('name') or
            title
        )
        matches = _search_works(plugin, edition_title, authors, timeout, log)
        if matches:
            return str(matches[0].get('work_id'))

    return None


def _collect_edition_cover_urls(node, output, seen, depth=0):
    """Collect full-size covers from all editions in `editions_blocks`.

    The extended work response usually does not include an `image` field for
    every edition. Instead it exposes `edition_id` plus `pic_num`. FantLab's
    full-size cover URL is stable and can be constructed from the edition ID:
    /images/editions/big/<edition_id>
    """
    if depth > 12 or node is None:
        return

    if isinstance(node, dict):
        edition_id = node.get('edition_id')
        pic_num = _int(node.get('pic_num'), 0)

        if edition_id and pic_num > 0:
            url = '%s/images/editions/big/%s' % (SITE, edition_id)
            if url not in seen:
                seen.add(url)
                output.append(url)

        # Keep support for explicit image URLs in case FantLab adds them.
        for key in ('image', 'cover', 'cover_url', 'image_url'):
            url = _image_url(node.get(key))
            if url and url not in seen:
                seen.add(url)
                output.append(url)

        for value in node.values():
            _collect_edition_cover_urls(value, output, seen, depth + 1)

    elif isinstance(node, list):
        for value in node:
            _collect_edition_cover_urls(value, output, seen, depth + 1)


def _all_cover_urls_for_work(plugin, work_id, timeout, log):
    work = _json(plugin, '/work/%s/extended' % work_id, timeout, log)
    urls, seen = [], set()

    # First show covers of concrete editions.
    _collect_edition_cover_urls(work.get('editions_blocks'), urls, seen)

    # Keep the work's default image as a fallback, but do not duplicate it.
    default_cover = _image_url(work.get('image'))
    if default_cover and default_cover not in seen:
        urls.append(default_cover)

    return urls

def download_cover(plugin, log, result_queue, abort, title, authors,
                   identifiers, timeout, get_best_cover):
    try:
        fantlab_id = identifiers.get('fantlab')
        work_id = _work_id_from_fantlab_identifier(
            plugin, fantlab_id, title, authors, timeout, log
        )

        if not work_id:
            from queue import Queue, Empty
            queue = Queue()
            identify(plugin, log, queue, abort, title, authors, identifiers, timeout)

            try:
                mi = queue.get(timeout=3)
                found_identifiers = mi.get_identifiers() or {}
                work_id = _work_id_from_fantlab_identifier(
                    plugin,
                    found_identifiers.get('fantlab'),
                    mi.title or title,
                    mi.authors or authors,
                    timeout,
                    log
                )
            except Empty:
                return

        if abort.is_set() or not work_id:
            return

        cover_urls = _all_cover_urls_for_work(plugin, work_id, timeout, log)
        log.info('FantLab: найдено обложек изданий: %s' % len(cover_urls))

        # Use calibre's native multi-cover helper. Together with
        # can_get_multiple_covers=True this creates a separate UI tile/file
        # for every cover instead of repeatedly overwriting one result.
        plugin.download_multiple_covers(
            title,
            authors,
            cover_urls,
            get_best_cover,
            timeout,
            result_queue,
            abort,
            log,
            prefs_name=None
        )

    except Exception:
        log.exception('FantLab cover download failed')

