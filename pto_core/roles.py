"""Роли участников проверки (P0.2.1). Права проверяет ядро при каждой операции, а не инструкции агентов.

Роли: engineer (инженер), critic (критик), agent (подагент-модель), reader (оператор читателей документов).
Роль назначает только действующий инженер, событием журнала; первого инженера задаёт init-case (или migrate-schema).
Один участник — одна действующая роль: критик не может быть инженером, агент — критиком или читателем.

ЭТО НЕ АУТЕНТИФИКАЦИЯ. Ядро не проверяет, кто на самом деле запустил команду: имя участника (--actor) заявляется.
Роли исключают смешение полномочий у заявленных имён (агент не выносит решений, критик не утверждает, инженер
не рецензирует), но не защищают от того, кто сознательно укажет чужое имя. Это ограничение указывается в отчётах."""
from .util import PtoError, today

ROLES = ("engineer", "critic", "agent", "reader")
ROLE_NAMES = {"engineer": "инженер", "critic": "критик", "agent": "агент", "reader": "читатель"}
RESERVED = ("система", "загрузка", "тест", "")


def role_of(store, actor):
    """Действующая роль участника или None."""
    r = store.one("SELECT role FROM role WHERE actor=? AND status='действует' ORDER BY id DESC LIMIT 1",
                  ((actor or "").strip(),))
    return r["role"] if r else None


def require(store, actor, roles, what):
    """Проверить, что участник имеет одну из ролей; иначе PtoError. -> роль."""
    r = role_of(store, actor)
    if r not in roles:
        need = " или ".join(ROLE_NAMES[x] for x in roles)
        have = ROLE_NAMES.get(r, "роль не назначена")
        raise PtoError(f"{what}: участник «{actor}» ({have}) не имеет права — требуется роль: {need}")
    return r


def _check_name(actor):
    a = (actor or "").strip()
    if a in RESERVED:
        raise PtoError(f"имя «{actor}» зарезервировано за ядром и не может получить роль")
    return a


def bootstrap(store, engineer):
    """Первый инженер проверки (внутри транзакции init-case или migrate-schema)."""
    a = _check_name(engineer)
    if store.one("SELECT id FROM role WHERE role='engineer' AND status='действует'"):
        raise PtoError("инженер проверки уже назначен; новые роли — командой add-role")
    store.insert("role", {"id": store.next_id("role", "ROL-"), "actor": a, "role": "engineer",
                          "status": "действует", "assigned_by": "init", "reason": "первый инженер проверки",
                          "date": today()})


def assign(store, by, actor, role, reason):
    if role not in ROLES:
        raise PtoError(f"роль «{role}» (допустимо: {', '.join(ROLES)})")
    if not (reason or "").strip():
        raise PtoError("назначение роли без основания не принимается")
    require(store, by, ("engineer",), "назначение роли")
    a = _check_name(actor)
    cur = role_of(store, a)
    if cur == role:
        raise PtoError(f"участник «{a}» уже имеет роль {ROLE_NAMES[role]}")
    if cur:
        raise PtoError(f"участник «{a}» уже имеет роль {ROLE_NAMES[cur]}: одна действующая роль на участника "
                       f"(сначала revoke-role)")
    rid = store.next_id("role", "ROL-")
    store.insert("role", {"id": rid, "actor": a, "role": role, "status": "действует", "assigned_by": by,
                          "reason": reason, "date": today()})
    return rid


def revoke(store, by, actor, reason):
    if not (reason or "").strip():
        raise PtoError("отзыв роли без основания не принимается")
    require(store, by, ("engineer",), "отзыв роли")
    row = store.one("SELECT * FROM role WHERE actor=? AND status='действует' ORDER BY id DESC LIMIT 1", (actor,))
    if not row:
        raise PtoError(f"у участника «{actor}» нет действующей роли")
    if row["role"] == "engineer" and store.one("SELECT COUNT(*) n FROM role WHERE role='engineer' "
                                               "AND status='действует'")["n"] <= 1:
        raise PtoError("нельзя отозвать роль последнего инженера проверки")
    store.update("role", row["id"], {"status": "отозвана", "reason": f"{row['reason']} | отозвана {by}: {reason}"})
    return row["id"]


def listing(store):
    return store.q("SELECT * FROM role ORDER BY id")
