from calibre.ebooks.metadata.sources.base import Source

class FantLabMetadata(Source):
    name = 'FantLab.ru'
    description = 'Загрузка метаданных и обложек из библиографической базы FantLab.ru'
    supported_platforms = ['windows', 'osx', 'linux']
    author = 'Bogdan Bystritskiy'
    version = (0, 2, 1)
    minimum_calibre_version = (6, 0, 0)

    capabilities = frozenset({'identify', 'cover'})
    touched_fields = frozenset({
        'title', 'authors', 'comments', 'publisher', 'pubdate',
        'series', 'series_index', 'tags', 'languages', 'identifier:isbn',
        'identifier:fantlab'
    })

    has_html_comments = True
    supports_gzip_transfer_encoding = True
    cached_cover_url_is_reliable = True
    can_get_multiple_covers = True
    prefer_results_with_isbn = False

    def identify(self, log, result_queue, abort, title=None, authors=None,
                 identifiers=None, timeout=30):
        from .source import identify
        return identify(self, log, result_queue, abort, title, authors,
                        identifiers or {}, timeout)

    def download_cover(self, log, result_queue, abort, title=None,
                       authors=None, identifiers=None, timeout=30,
                       get_best_cover=False):
        from .source import download_cover
        return download_cover(self, log, result_queue, abort, title, authors,
                              identifiers or {}, timeout, get_best_cover)

    def get_book_url(self, identifiers):
        value = identifiers.get('fantlab')
        if not value:
            return None
        value = str(value)
        if value.startswith('edition:'):
            entity, entity_id = 'edition', value.split(':', 1)[1]
        else:
            entity, entity_id = 'work', value.replace('work:', '')
        return ('fantlab', value, 'https://fantlab.ru/%s%s' % (entity, entity_id))
