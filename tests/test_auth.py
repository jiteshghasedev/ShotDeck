"""Active Directory authentication.

No ldap3 install and no domain controller: the bind path takes an injectable
connect() factory, and the local group check is patched at the module level.
"""

import os

import auth
from auth import ad_auth, config as auth_config, group_check

CFG = auth_config.AuthConfig({
    "domain": "5and8.net",
    "netbios": "5AND8",
    "host": "dc01.5and8.net",
    "port": 636,
    "use_ssl": True,
    "base_dn": "DC=5and8,DC=net",
    "upn_template": "{username}@5and8.net",
    "required_group": "ai-users",
    "required_group_dn": "CN=ai-users,CN=Users,DC=5and8,DC=net",
})


# -- fakes -----------------------------------------------------------------

class FakeAttr:
    def __init__(self, values):
        self.values = list(values)

    def __str__(self):
        return str(self.values[0]) if self.values else ""


class FakeEntry:
    def __init__(self, **attrs):
        self._attrs = {k: FakeAttr(v if isinstance(v, list) else [v])
                       for k, v in attrs.items()}

    def __contains__(self, name):
        return name in self._attrs

    def __getattr__(self, name):
        try:
            return self.__dict__["_attrs"][name]
        except KeyError:
            raise AttributeError(name)


class FakeConnection:
    """Speaks the ldap3 Connection subset group_check uses.

    nested=False makes the transitive matching-rule search come back empty, so
    the memberOf fallback is what answers.
    """

    def __init__(self, entry=None, nested=True):
        self.entry = entry
        self.nested = nested
        self.entries = []
        self.unbound = False

    def search(self, base, flt, attributes=None):
        if group_check.LDAP_MATCHING_RULE_IN_CHAIN in flt and not self.nested:
            self.entries = []
        elif self.entry is None:
            self.entries = []
        else:
            self.entries = [self.entry]
        return True

    def unbind(self):
        self.unbound = True


def member_entry():
    return FakeEntry(sAMAccountName="jitesh",
                     displayName="Jitesh Ghase",
                     memberOf=["CN=ai-users,CN=Users,DC=5and8,DC=net",
                               "CN=artists,CN=Users,DC=5and8,DC=net"])


def outsider_entry():
    return FakeEntry(sAMAccountName="guest",
                     displayName="Guest",
                     memberOf=["CN=artists,CN=Users,DC=5and8,DC=net"])


def connect_ok(entry, nested=True):
    def _connect(cfg, username, password):
        assert password, "bind must receive the password"
        return FakeConnection(entry, nested=nested)
    return _connect


def connect_bad_password(cfg, username, password):
    raise ad_auth.AuthError("login failed: invalidCredentials")


class _Env:
    """Set env vars for the body of a test and put them back afterwards."""

    def __init__(self, **kw):
        self.kw = kw
        self.old = {}

    def __enter__(self):
        for k, v in self.kw.items():
            self.old[k] = os.environ.get(k)
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        return self

    def __exit__(self, *exc):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _no_dev():
    return _Env(SGDESK_DEV_USER=None, SGDESK_DEV=None)


# -- config ----------------------------------------------------------------

def test_config_defaults_fill_missing_keys():
    cfg = auth_config.AuthConfig({"domain": "5and8.net"})
    assert cfg.port == 636
    assert cfg.use_ssl is True
    assert cfg.system_login_check == "local"


def test_config_upn_and_down_level():
    assert CFG.upn("jitesh") == "jitesh@5and8.net"
    assert CFG.down_level("jitesh") == "5AND8\\jitesh"


def test_config_normalizes_either_login_format():
    assert CFG.normalize_username("5AND8\\jitesh") == "jitesh"
    assert CFG.normalize_username("jitesh@5and8.net") == "jitesh"
    assert CFG.normalize_username("  jitesh ") == "jitesh"


def test_config_validate_flags_incomplete_settings():
    problems = auth_config.AuthConfig({}).validate()
    assert any("domain" in p for p in problems)
    assert any("required_group" in p for p in problems)
    assert CFG.validate() == [], CFG.validate()


def test_config_validate_rejects_ssl_on_the_cleartext_port():
    cfg = auth_config.AuthConfig(dict(CFG._data, port=389, use_ssl=True))
    assert any("389" in p for p in cfg.validate())


def test_bundled_config_file_loads():
    cfg = auth_config.load()
    assert cfg.domain == "5and8.net"
    assert cfg.required_group == "ai-users"
    assert cfg.validate() == [], cfg.validate()


def test_missing_config_file_is_not_fatal():
    cfg = auth_config.load("/nonexistent/auth_config.yml")
    assert cfg.validate(), "an empty config must report problems"


# -- group checks ----------------------------------------------------------

def test_ldap_group_check_accepts_a_member():
    conn = FakeConnection(member_entry())
    assert group_check.in_group_ldap(conn, "jitesh", CFG) is True


def test_ldap_group_check_denies_a_non_member():
    conn = FakeConnection(outsider_entry(), nested=False)
    assert group_check.in_group_ldap(conn, "guest", CFG) is False


def test_ldap_group_check_is_inconclusive_for_an_unknown_user():
    conn = FakeConnection(None, nested=False)
    assert group_check.in_group_ldap(conn, "nobody", CFG) is None


def test_ldap_group_check_matches_by_cn_when_the_container_differs():
    entry = FakeEntry(sAMAccountName="jitesh",
                      memberOf=["CN=ai-users,OU=Groups,DC=5and8,DC=net"])
    conn = FakeConnection(entry, nested=False)
    assert group_check.in_group_ldap(conn, "jitesh", CFG) is True


def test_local_group_check_is_tri_state():
    original = group_check.local_groups
    try:
        group_check.local_groups = lambda u, timeout=5: ["domain users",
                                                         "ai-users"]
        assert group_check.in_group_local("jitesh", "ai-users") is True
        group_check.local_groups = lambda u, timeout=5: ["domain users"]
        assert group_check.in_group_local("jitesh", "ai-users") is False
        group_check.local_groups = lambda u, timeout=5: None
        assert group_check.in_group_local("jitesh", "ai-users") is None
    finally:
        group_check.local_groups = original


def test_ldap_filter_escapes_injection_characters():
    assert group_check._escape("a)(b*") == "a\\29\\28b\\2a"


# -- bind path -------------------------------------------------------------

def test_bind_authorizes_a_group_member():
    result = ad_auth.authenticate_password(
        "5AND8\\jitesh", "secret", cfg=CFG, connect=connect_ok(member_entry()))
    assert result.authorized is True
    assert result.method == auth.BIND
    assert result.login == "jitesh"
    assert result.display_name == "Jitesh Ghase"


def test_bind_denies_a_non_member():
    result = ad_auth.authenticate_password(
        "guest", "secret", cfg=CFG,
        connect=connect_ok(outsider_entry(), nested=False))
    assert result.authorized is False
    assert "ai-users" in result.reason


def test_bind_denies_a_bad_password():
    result = ad_auth.authenticate_password(
        "jitesh", "wrong", cfg=CFG, connect=connect_bad_password)
    assert result.authorized is False
    assert "invalidCredentials" in result.reason


def test_bind_requires_both_fields():
    result = ad_auth.authenticate_password("jitesh", "", cfg=CFG,
                                           connect=connect_ok(member_entry()))
    assert result.authorized is False


def test_bind_unbinds_the_connection():
    conn = FakeConnection(member_entry())
    ad_auth.authenticate_password("jitesh", "secret", cfg=CFG,
                                  connect=lambda *a: conn)
    assert conn.unbound is True


# -- sso path and entry point ---------------------------------------------

def test_sso_authorizes_a_local_group_member():
    original = group_check.local_groups
    try:
        group_check.local_groups = lambda u, timeout=5: ["ai-users"]
        result = ad_auth.authenticate_system_login(CFG, username="jitesh")
        assert result.authorized is True
        assert result.method == auth.SSO
    finally:
        group_check.local_groups = original


def test_sso_denies_a_local_non_member():
    original = group_check.local_groups
    try:
        group_check.local_groups = lambda u, timeout=5: ["domain users"]
        result = ad_auth.authenticate_system_login(CFG, username="guest")
        assert result.authorized is False
        assert "ai-users" in result.reason
    finally:
        group_check.local_groups = original


def test_authenticate_prefers_sso_and_never_prompts():
    calls = []
    original = group_check.local_groups
    try:
        group_check.local_groups = lambda u, timeout=5: ["ai-users"]
        with _no_dev():
            result = ad_auth.authenticate(
                cfg=CFG, prompt=lambda cfg, msg: calls.append(msg) or None)
        assert result.method == auth.SSO
        assert calls == [], "SSO must not reach the prompt"
    finally:
        group_check.local_groups = original


def test_authenticate_falls_back_to_the_prompt():
    original = group_check.local_groups
    try:
        group_check.local_groups = lambda u, timeout=5: None
        with _no_dev():
            result = ad_auth.authenticate(
                cfg=CFG,
                prompt=lambda cfg, msg: ("jitesh", "secret"),
                connect=connect_ok(member_entry()))
        assert result.authorized is True
        assert result.method == auth.BIND
    finally:
        group_check.local_groups = original


def test_authenticate_stops_after_max_attempts():
    original = group_check.local_groups
    tries = []
    try:
        group_check.local_groups = lambda u, timeout=5: None
        with _no_dev():
            result = ad_auth.authenticate(
                cfg=CFG,
                prompt=lambda cfg, msg: tries.append(msg) or ("jitesh", "wrong"),
                connect=connect_bad_password)
        assert result.authorized is False
        assert len(tries) == ad_auth.MAX_ATTEMPTS
    finally:
        group_check.local_groups = original


def test_authenticate_honours_a_cancelled_prompt():
    original = group_check.local_groups
    try:
        group_check.local_groups = lambda u, timeout=5: None
        with _no_dev():
            result = ad_auth.authenticate(cfg=CFG, prompt=lambda cfg, msg: None)
        assert result.authorized is False
        assert result.reason == "login cancelled"
    finally:
        group_check.local_groups = original


def test_authenticate_denies_headlessly_without_a_prompt():
    original = group_check.local_groups
    try:
        group_check.local_groups = lambda u, timeout=5: None
        with _no_dev():
            result = ad_auth.authenticate(cfg=CFG, prompt=None)
        assert result.authorized is False
    finally:
        group_check.local_groups = original


def test_dev_user_bypasses_active_directory():
    with _Env(SGDESK_DEV_USER="jitesh"):
        result = ad_auth.authenticate(cfg=CFG)
    assert result.authorized is True
    assert result.method == auth.DEV
    assert result.login == "jitesh"


def test_disabled_config_lets_the_os_user_through():
    cfg = auth_config.AuthConfig(dict(CFG._data, enabled=False))
    with _no_dev():
        result = ad_auth.authenticate(cfg=cfg)
    assert result.authorized is True
    assert result.method == auth.DISABLED


def test_windows_reads_the_logged_in_users_groups_from_whoami():
    import getpass
    import types
    from auth import group_check

    def run(cmd, **kw):
        assert cmd[:2] == ["whoami", "/groups"]
        return types.SimpleNamespace(returncode=0, stdout=(
            '"Everyone","Well-known group","S-1-1-0","Mandatory group"\n'
            '"STUDIO\\ai-users","Group","S-1-5-21-1","Mandatory group"\n'))

    me = getpass.getuser()
    assert group_check.windows_groups(me, run=run) == ["Everyone", "ai-users"]
    assert group_check.windows_groups("STUDIO\\" + me, run=run)[-1] == \
        "ai-users"
    assert group_check.windows_groups("someone_else", run=run) is None
    failed = lambda cmd, **kw: types.SimpleNamespace(returncode=1, stdout="")
    assert group_check.windows_groups(me, run=failed) is None
