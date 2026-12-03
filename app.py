import html as htmllib, json, os, re, sqlite3, time
from datetime import datetime, timedelta, timezone
from functools import wraps
from urllib.request import Request, urlopen

from flask import (Flask, abort, flash, g, redirect, render_template,
                   request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__, static_folder="public", static_url_path="")
app.secret_key = os.environ.get("SECRET_KEY", "dev-only-key")
ON_VERCEL = bool(os.environ.get("VERCEL"))
DB = "/tmp/gamenews.db" if ON_VERCEL else "gamenews.db"

GAMES = {"rust": {"name": "Rust", "color": "#b8461b"},
         "dota": {"name": "Dota 2", "color": "#3a4fb5"}}
KINDS = {"update": "Обновление", "patch": "Патч", "event": "Событие", "guide": "Гайд"}
STEAM_NEWS = "https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/"
STEAM_APPS = {"rust": 252490, "dota": 570}
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля",
          "августа", "сентября", "октября", "ноября", "декабря"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password TEXT NOT NULL, is_admin INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS news(id INTEGER PRIMARY KEY, game TEXT NOT NULL, title TEXT NOT NULL, summary TEXT DEFAULT '', body TEXT NOT NULL, image TEXT DEFAULT '', kind TEXT DEFAULT 'guide', version TEXT DEFAULT '', source TEXT DEFAULT '', views INTEGER DEFAULT 0, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS comments(id INTEGER PRIMARY KEY, news_id INTEGER NOT NULL, user_id INTEGER NOT NULL, body TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS likes(user_id INTEGER, news_id INTEGER, PRIMARY KEY(user_id, news_id));
CREATE TABLE IF NOT EXISTS favs(user_id INTEGER, news_id INTEGER, PRIMARY KEY(user_id, news_id));
"""

# Стартовые материалы, чтобы сайт не был пустым (в том числе после сброса базы на Vercel)
RUST_SRC, DOTA_SRC, DOTA_NEWS = "https://rust.facepunch.com/", "https://www.dota2.com/patches", "https://www.dota2.com/news"
SEED = [
    dict(game="rust", kind="update", version="Декабрь 2026", created="2026-12-03 12:00:00", source=RUST_SRC,
         title="Rust, декабрь 2026: что ожидается в обновлении 3 декабря",
         summary="Первый четверг месяца — день обновления и вайпа. Что известно ещё до выхода официального девблога.",
         body="Ежемесячное обновление Rust выходит в первый четверг месяца, и в декабре 2026 это 3 декабря. По данным сторонних сайтов, которые следят за публичной историей изменений Facepunch, релиз ожидается около 19:00 UTC вместе с принудительным вайпом на серверах. Официального девблога на момент подготовки материала ещё не было, поэтому состав обновления предварительный.\n\nЧаще всего в превью называют следующее: Rust Premium, необязательную подписку, к которой готовят набор скинов на дверь, металлический нагрудник и кодовый замок, а также подвеску для оружия и дизайны татуировок; татуировки на новой модели персонажа; обновление дождя с мокрой землёй и каплями на модели оружия; перестановку технологических деревьев (электрика и IO, уровни 1–3); скины Workshop для оконных амбразур. По отдельным данным, часть кастомизации персонажа отложена, так что итоговый список может отличаться.\n\nВладельцам серверов Facepunch заранее сообщил: старый способ принудительно загружать клиенту другую карту через сообщение «Approved» перестанет работать, и плагины, которые на нём построены, сломаются. Когда выйдет официальный девблог, ориентируйся на него: он главнее любых превью."),
    dict(game="rust", kind="update", version="Ноябрь 2026", created="2026-11-05 19:00:00", source=RUST_SRC,
         title="Printed and Polished: ноябрьское обновление Rust",
         summary="Переработка чертежей, новый Uzi 9mm и крупнейшее на тот момент обновление оптимизации.",
         body="Ноябрьское обновление Rust, которое Facepunch назвал Printed and Polished, принесло переработку чертежей (Blueprint Rework), новый пистолет-пулемёт Uzi 9mm и, по словам разработчиков, самое большое обновление оптимизации на сегодняшний день. Кроме этого в нём много исправлений ошибок, переработок и улучшений удобства.\n\nВ том же девблоге Facepunch сообщил, что Rust Premium скоро появится и это не боевой пропуск, а ещё предупредил, что со следующего обновления старый способ принудительной загрузки карты будет заблокирован.\n\nЧтобы обновление заработало, серверам нужен апдейт, а игре в Steam нужно обновить клиент. После вайп-дня сначала дождись обновления клиента, потом заходи."),
    dict(game="rust", kind="guide", version="", created="2026-10-02 10:00:00", source="",
         title="Как работают обновления и вайпы в Rust",
         summary="Когда выходят обновления и почему в этот день серверы сбрасываются.",
         body="Официальные обновления Rust выходят раз в месяц, в первый четверг, обычно около 19:00 UTC. В этот день на серверах проходит принудительный вайп: карта и постройки сбрасываются, и все начинают заново.\n\nУ серверов сообществ могут быть свои расписания, например еженедельные вайпы или вайпы чертежей. Расписание конкретного сервера смотри в его описании или на странице сервера. Ближайшую дату официального обновления показывает счётчик на главной странице."),
    dict(game="dota", kind="event", version="Cosmic Chaos", created="2026-12-02 16:24:00", source=DOTA_NEWS,
         title="The Dark Carnival Returns: в Dota 2 стартовало событие Cosmic Chaos",
         summary="Новый кооперативный режим на четверых, новая местность, персоны и финал сюжетной линии.",
         body="2 декабря 2026 года в Dota 2 началось событие The Dark Carnival Returns: Cosmic Chaos. По описанию Valve, брат Ringmaster, некромант Cogliacci, выпускает Тёмных Древних из их космической тюрьмы.\n\nВ событии заявлены новый кооперативный игровой режим для четырёх игроков, новая местность (terrain), новые персоны и косметика, а также завершение одной из самых безумных сюжетных линий событий Dota с полностью озвученными героями. Условия участия и награды смотри в официальном анонсе."),
    dict(game="dota", kind="patch", version="7.42a", created="2026-11-24 20:00:00", source=DOTA_SRC,
         title="Патч 7.42a: исправления и баланс после большого обновления",
         summary="Вылеты сервера, правки Eye of Skadi, Abaddon, Beastmaster, Broodmother и поведения нейтралов.",
         body="Патч 7.42a вышел 24 ноября 2026 года и в основном исправляет ошибки после большого обновления 7.42. Исправлены вылеты сервера при смерти Тормента, при сборке Ristul's Devotion, при отражении Grappling Claw у Kez и вылет, связанный с Sticky Bomb у Techies. Поправили приоритет приказов в очереди, поведение команды «стоп» и несколько проблем с лесными лагерями и крипами на линиях.\n\nБаланс предметов: Eye of Skadi теперь даёт +32 ко всем характеристикам вместо +35; стоимость здоровья Sling Grenade у Bloodslinger выросла со 75 до 100. Нейтральный крип Radigull держит Eggstremism 2,5 секунды вместо 2.\n\nГерои: у Abaddon Withering Mist снижает восстановление здоровья на 35% + 1% за уровень вместо 40% + 1%, а перезарядка Aphotic Shield теперь 13/11/9/7 секунд вместо 12/10/8/6. У Beastmaster здоровье Thunderhide уменьшено с 2200 до 2100. У Broodmother Spawn Spiderlings теперь стоит 100/125/150 маны вместо 100.\n\nМеханики: способности с векторным нацеливанием при отражении теперь отражаются в противоположную сторону от исходного броска (Walrus Kick, Nightmare, Rebound), а нейтралы, получившие урон под Smoke of Deceit, пытаются убежать."),
    dict(game="dota", kind="patch", version="7.42", created="2026-11-18 20:00:00", source=DOTA_SRC,
         title="Патч 7.42: что изменилось в Dota 2",
         summary="Крупный патч: правки почти для каждого героя, новые предметы и изменения базовых механик.",
         body="7.42 это крупный геймплейный патч Dota 2, вышедший 18 ноября 2026 года. По отзывам прессы, он затронул почти каждого героя, добавил новые предметы и изменил механики, которые не трогали годами.\n\nСреди базовых правок: пассивный прирост золота, базовое здоровье и появление крипов. Самое заметное новшество это характеристика Item Potency: теперь иллюзии могут использовать большинство предметов с эффектом при ударе, но с 20% эффективности.\n\nОтдельно Valve добавила возможность назначать горячие клавиши на отдельные способности: Invoked Spells у Invoker, песни у Largo и способности Sai у Kez. Точные числа изменений по каждому герою смотри в официальных патчноутах."),
    dict(game="rust", kind="guide", version="", created="2026-10-01 10:00:00", source="",
         title="Первая ночь в Rust: что делать новичку",
         summary="Короткий план на первые минуты после появления на карте.",
         body="Начните со сбора базовых ресурсов: дерево, камень и ткань. Из них можно сделать первые инструменты и спальный мешок, чтобы возрождаться рядом со своим убежищем.\n\nК ночи постарайтесь иметь хотя бы маленькую базу с дверью. Не носите с собой всё ценное: в Rust любой игрок может оказаться опасным."),
    dict(game="rust", kind="guide", version="", created="2026-10-01 11:00:00", source="",
         title="Вайп в Rust: как к нему подготовиться",
         summary="Что такое вайп и почему стоит планировать первые дни заранее.",
         body="Вайп означает, что карта и постройки на сервере сбрасываются, и все начинают с нуля. Сервера делают это по расписанию, которое обычно указано в описании сервера.\n\nЛучше заранее выбрать сервер и режим, найти напарников и договориться, чем вы займётесь в первые часы: добычей, постройкой базы или поиском оружия."),
    dict(game="dota", kind="guide", version="", created="2026-10-01 12:00:00", source="",
         title="Драфт в Dota 2: зачем он нужен",
         summary="Выбор героев решает многое ещё до начала игры.",
         body="Драфт это этап, на котором команды по очереди банят и выбирают героев. Хороший драфт даёт команде набор героев, которые дополняют друг друга и закрывают слабые места.\n\nПри выборе стоит думать о том, как вы начнёте игру, кто будет наносить основной урон и чем вы ответите на героев противника."),
    dict(game="dota", kind="guide", version="", created="2026-10-01 13:00:00", source="",
         title="Лайнинг в Dota 2: как выбрать линию",
         summary="Основы расстановки героев по линиям в начале матча.",
         body="В начале игры герои расходятся по линиям: лёгкая линия, центральная и сложная. На каждой нужно получать золото и опыт и не отдавать преимущество врагу.\n\nНовичкам полезно запоминать, какие герои чувствуют себя уверенно на той или иной линии, и учиться следить за миникартой, чтобы вовремя помочь союзникам."),
]

NEWS_SQL = ("SELECT n.*, (SELECT COUNT(*) FROM likes WHERE news_id=n.id) likes, "
            "(SELECT COUNT(*) FROM comments WHERE news_id=n.id) comments FROM news n")


def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_):
    conn = g.pop("db", None)
    if conn:
        conn.close()


def q(sql, args=(), one=False):
    rows = db().execute(sql, args).fetchall()
    return (rows[0] if rows else None) if one else rows


def run(sql, args=()):
    cur = db().execute(sql, args)
    db().commit()
    return cur


def init():
    with sqlite3.connect(DB) as c:
        c.executescript(SCHEMA)
        # Админ создаётся из переменных окружения. Локально по умолчанию admin / admin123.
        user = os.environ.get("ADMIN_USER") or (None if ON_VERCEL else "admin")
        pwd = os.environ.get("ADMIN_PASSWORD") or (None if ON_VERCEL else "admin123")
        if user and pwd and not c.execute("SELECT 1 FROM users WHERE username=?", (user,)).fetchone():
            c.execute("INSERT INTO users(username,password,is_admin) VALUES(?,?,1)",
                      (user, generate_password_hash(pwd)))
        have = {r[1] for r in c.execute("PRAGMA table_info(news)")}
        for col, ddl in (("kind", "TEXT DEFAULT 'guide'"), ("version", "TEXT DEFAULT ''"), ("source", "TEXT DEFAULT ''")):
            if col not in have:  # база от прошлой версии: добавляем новые столбцы
                c.execute(f"ALTER TABLE news ADD COLUMN {col} {ddl}")
        for s in SEED:
            if c.execute("SELECT 1 FROM news WHERE title=?", (s["title"],)).fetchone():
                if s["kind"] == "guide":
                    c.execute("UPDATE news SET created=? WHERE title=?", (s["created"], s["title"]))
                continue
            c.execute("INSERT INTO news(game,kind,version,title,summary,body,source,created) VALUES(?,?,?,?,?,?,?,?)",
                      (s["game"], s["kind"], s["version"], s["title"], s["summary"], s["body"], s["source"], s["created"]))


init()


@app.before_request
def load_user():
    g.user = q("SELECT * FROM users WHERE id=?", (session["uid"],), one=True) if "uid" in session else None


@app.context_processor
def inject():
    return {"GAMES": GAMES, "KINDS": KINDS}


@app.template_filter("d")
def fmt_date(s):
    return f"{s[8:10]}.{s[5:7]}.{s[:4]}" if s else ""


@app.template_filter("ru_dt")
def ru_dt(dt):
    return f"{dt.day} {MONTHS[dt.month - 1]} {dt.year}, {dt:%H:%M} UTC"


@app.template_filter("paras")
def paras(text):
    return [p.strip() for p in (text or "").replace("\r\n", "\n").split("\n\n") if p.strip()]


def next_rust_update(now=None):
    """Официальное обновление Rust выходит в первый четверг месяца около 19:00 UTC."""
    now = now or datetime.now(timezone.utc)
    y, m = now.year, now.month
    while True:
        d = datetime(y, m, 1, 19, tzinfo=timezone.utc)
        d += timedelta(days=(3 - d.weekday()) % 7)
        if d > now:
            return d
        m += 1
        if m > 12:
            y, m = y + 1, 1


def fetch_json(url):
    req = Request(url, headers={"User-Agent": "Mozilla/5.0 GameNews/1.0", "Accept": "application/json"})
    with urlopen(req, timeout=8) as r:
        return json.load(r)


def clean(text):
    text = re.sub(r"\[img\].*?\[/img\]", " ", text or "", flags=re.S)
    text = re.sub(r"\[/?[A-Za-z0-9*]+(=[^\]]*)?\]", " ", text)
    text = re.sub(r"https?://\S+|\{STEAM_CLAN_IMAGE\}\S*", " ", text)
    return " ".join(htmllib.unescape(text).split())


_feeds, feed_error = {}, ""


def steam_news(game, limit=8):
    """Официальные новости игры из Steam (кэш 10 минут). При сбое отдаёт старые данные или пустой список."""
    global feed_error
    hit = _feeds.get(game)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    try:
        data = fetch_json(f"{STEAM_NEWS}?appid={STEAM_APPS[game]}&count=20&maxlength=700&format=json")
        items = data["appnews"]["newsitems"]
        items = [i for i in items if i.get("feedname") == "steam_community_announcements"] or items
        out = [{"title": i["title"], "url": i["url"], "date": datetime.fromtimestamp(i["date"], timezone.utc),
                "text": clean(i.get("contents", ""))[:280]} for i in items[:limit]]
        _feeds[game] = (time.time(), out)
        return out
    except Exception as e:
        feed_error = f"{type(e).__name__}: {e}"
        return hit[1] if hit else []


def login_required(f):
    @wraps(f)
    def wrapper(*a, **kw):
        if not g.user:
            return redirect(url_for("login"))
        return f(*a, **kw)
    return wrapper


def admin_required(f):
    @wraps(f)
    @login_required
    def wrapper(*a, **kw):
        if not g.user["is_admin"]:
            abort(403)
        return f(*a, **kw)
    return wrapper


# ---------- публичная часть ----------
@app.route("/")
@app.route("/game/<game>")
def home(game=None):
    if game and game not in GAMES:
        abort(404)
    s = request.args.get("s", "").strip()
    kind = request.args.get("kind", "")
    conds, args = [], []
    if kind in KINDS:
        conds.append("n.kind=?"); args.append(kind)
    if game:
        conds.append("n.game=?"); args.append(game)
    if s:
        conds.append("(n.title LIKE ? OR n.summary LIKE ?)"); args += [f"%{s}%"] * 2
    sql = NEWS_SQL + (" WHERE " + " AND ".join(conds) if conds else "") + " ORDER BY n.created DESC, n.id DESC"
    title = f"Поиск: {s}" if s else (GAMES[game]["name"] if game else "Все новости")
    main = not (game or s or kind)
    latest = lambda g_, k: q(NEWS_SQL + " WHERE n.game=? AND n.kind=? ORDER BY n.created DESC LIMIT 1", (g_, k), one=True)
    return render_template("index.html", news=q(sql, args), title=title, game=game, kind=kind,
                           popular=q(NEWS_SQL + " ORDER BY n.views DESC LIMIT 5"),
                           wipe=next_rust_update() if main else None,
                           last_rust=latest("rust", "update") if main else None,
                           last_patch=latest("dota", "patch") if main else None)


@app.route("/updates")
def updates():
    feeds = {k: steam_news(k) for k in STEAM_APPS}
    return render_template("updates.html", feeds=feeds, error=feed_error, wipe=next_rust_update())


@app.route("/news/<int:id>")
def article(id):
    run("UPDATE news SET views=views+1 WHERE id=?", (id,))
    n = q(NEWS_SQL + " WHERE n.id=?", (id,), one=True) or abort(404)
    comments = q("SELECT c.*, u.username FROM comments c JOIN users u ON u.id=c.user_id "
                 "WHERE c.news_id=? ORDER BY c.created, c.id", (id,))
    liked = faved = False
    if g.user:
        liked = bool(q("SELECT 1 FROM likes WHERE user_id=? AND news_id=?", (g.user["id"], id), one=True))
        faved = bool(q("SELECT 1 FROM favs WHERE user_id=? AND news_id=?", (g.user["id"], id), one=True))
    return render_template("article.html", n=n, comments=comments, liked=liked, faved=faved)


def toggle(table, id):
    if not q("SELECT 1 FROM news WHERE id=?", (id,), one=True):
        abort(404)
    uid = g.user["id"]
    if q(f"SELECT 1 FROM {table} WHERE user_id=? AND news_id=?", (uid, id), one=True):
        run(f"DELETE FROM {table} WHERE user_id=? AND news_id=?", (uid, id))
    else:
        run(f"INSERT INTO {table}(user_id,news_id) VALUES(?,?)", (uid, id))
    return redirect(request.referrer or url_for("article", id=id))


@app.post("/like/<int:id>")
@login_required
def like(id):
    return toggle("likes", id)


@app.post("/fav/<int:id>")
@login_required
def fav(id):
    return toggle("favs", id)


@app.route("/favorites")
@login_required
def favorites():
    news = q(NEWS_SQL + " JOIN favs f ON f.news_id=n.id WHERE f.user_id=? ORDER BY n.created DESC", (g.user["id"],))
    return render_template("index.html", news=news, title="Избранное", popular=[], game=None, kind="", wipe=None)


@app.post("/news/<int:id>/comment")
@login_required
def comment(id):
    body = request.form.get("body", "").strip()[:1000]
    if body and q("SELECT 1 FROM news WHERE id=?", (id,), one=True):
        run("INSERT INTO comments(news_id,user_id,body) VALUES(?,?,?)", (id, g.user["id"], body))
    return redirect(url_for("article", id=id) + "#comments")


@app.post("/comment/<int:id>/delete")
@login_required
def del_comment(id):
    c = q("SELECT * FROM comments WHERE id=?", (id,), one=True) or abort(404)
    if c["user_id"] != g.user["id"] and not g.user["is_admin"]:
        abort(403)
    run("DELETE FROM comments WHERE id=?", (id,))
    return redirect(request.referrer or url_for("article", id=c["news_id"]))


# ---------- авторизация ----------
@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        u, p = request.form["username"].strip(), request.form["password"]
        if len(u) < 3 or len(p) < 6:
            flash("Логин от 3 символов, пароль от 6.")
        elif q("SELECT 1 FROM users WHERE username=?", (u,), one=True):
            flash("Такой логин уже занят.")
        else:
            session["uid"] = run("INSERT INTO users(username,password) VALUES(?,?)",
                                 (u, generate_password_hash(p))).lastrowid
            return redirect(url_for("home"))
    return render_template("auth.html", mode="register")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        u = q("SELECT * FROM users WHERE username=?", (request.form["username"].strip(),), one=True)
        if u and check_password_hash(u["password"], request.form["password"]):
            session["uid"] = u["id"]
            return redirect(url_for("home"))
        flash("Неверный логин или пароль.")
    return render_template("auth.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))


# ---------- админ-панель ----------
@app.route("/admin")
@admin_required
def admin():
    count = lambda t: q(f"SELECT COUNT(*) c FROM {t}", one=True)["c"]
    stats = [("Пользователей", count("users")), ("Новостей", count("news")),
             ("Комментариев", count("comments")), ("Лайков", count("likes"))]
    return render_template("admin.html", stats=stats,
                           news=q(NEWS_SQL + " ORDER BY n.created DESC, n.id DESC"),
                           comments=q("SELECT c.*, u.username, n.title FROM comments c "
                                      "JOIN users u ON u.id=c.user_id JOIN news n ON n.id=c.news_id "
                                      "ORDER BY c.id DESC LIMIT 10"))


@app.route("/admin/news/new", methods=["GET", "POST"])
@app.route("/admin/news/<int:id>/edit", methods=["GET", "POST"])
@admin_required
def edit(id=None):
    n = q("SELECT * FROM news WHERE id=?", (id,), one=True) if id else None
    if id and not n:
        abort(404)
    if request.method == "POST":
        f = request.form
        img = f.get("image", "").strip()
        web = lambda u: u if u.startswith(("http://", "https://")) else ""
        vals = (f["game"] if f["game"] in GAMES else "rust", f["title"].strip(), f["summary"].strip(),
                f["body"].strip(), web(img), f["kind"] if f["kind"] in KINDS else "guide",
                f.get("version", "").strip(), web(f.get("source", "").strip()))
        if not vals[1] or not vals[3]:
            flash("Нужны заголовок и текст.")
            n = f
        else:
            if id:
                run("UPDATE news SET game=?,title=?,summary=?,body=?,image=?,kind=?,version=?,source=? WHERE id=?", vals + (id,))
            else:
                id = run("INSERT INTO news(game,title,summary,body,image,kind,version,source) VALUES(?,?,?,?,?,?,?,?)", vals).lastrowid
            flash("Новость сохранена.")
            return redirect(url_for("article", id=id))
    return render_template("edit.html", n=n, editing=bool(id))


@app.post("/admin/news/<int:id>/delete")
@admin_required
def del_news(id):
    for t in ("comments", "likes", "favs"):
        run(f"DELETE FROM {t} WHERE news_id=?", (id,))
    run("DELETE FROM news WHERE id=?", (id,))
    flash("Новость удалена.")
    return redirect(url_for("admin"))


if __name__ == "__main__":
    app.run(debug=True)
