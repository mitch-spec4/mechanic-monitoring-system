"""Long lists a page at a time: ?page=2&per_page=25, and ?q= to search them.

Without ?page the whole list comes back as before, for the screens that need all of it (the
technician's phone, which keeps its jobs for when there's no signal). ?open=1 keeps only what
isn't finished, so a dashboard needn't load everything the company ever had."""
from math import ceil

from flask import jsonify, request

from app import db
from app.utils.validation import integer

PER_PAGE = 25
MAX_PER_PAGE = 100
MAX_SEARCH = 100
# What a list returns when no ?page= is asked for: a company with more than this gets the first ones, and
# asks for the rest by page. (Without a cap, one request could ask for every row a company has.)
MAX_UNPAGED = 1000


def matches(columns):
    """The condition "any of `columns` contains ?q=" (any case), or None with no search.
    Wildcards typed in the search are taken literally."""
    words = (request.args.get("q") or "").strip()[:MAX_SEARCH]
    if not words:
        return None
    pattern = "%" + words.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    return db.or_(*[column.ilike(pattern, escape="\\") for column in columns])


def wanted(name):
    """A yes/no filter in the address, like ?open=1."""
    return request.args.get(name) in ("1", "true")


def only(query, column, name, label):
    """Narrow a list to ?<name>=<id> (a manager looking at one technician), when it's given."""
    if name not in request.args:
        return query
    return query.filter(column == integer(request.args, name, label))


def searched(query, columns):
    condition = matches(columns)
    return query if condition is None else query.filter(condition)


def listing(query, key, serialize, prepare=None):
    """The JSON for a list: all of it, or with ?page= one page and where it sits.

    With `prepare`, it's called once with the rows (to load what they need in one query) and its
    result is passed to serialize(row, prepared)."""

    def rows_out(rows):
        if prepare is None:
            return [serialize(row) for row in rows]
        prepared = prepare(rows)
        return [serialize(row, prepared) for row in rows]

    if "page" not in request.args:
        return jsonify(**{key: rows_out(query.limit(MAX_UNPAGED).all())})
    page = integer(request.args, "page", "Page", minimum=1) or 1
    per_page = integer(request.args, "per_page", "Per page", minimum=1, maximum=MAX_PER_PAGE) or PER_PAGE
    total = query.order_by(None).count()
    rows = query.limit(per_page).offset((page - 1) * per_page).all()
    return jsonify(**{key: rows_out(rows)}, page=page, per_page=per_page, total=total, pages=max(1, ceil(total / per_page)))
