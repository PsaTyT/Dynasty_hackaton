import OfficialPublications from './OfficialPublications';
import { useCallback, useEffect, useState, type FormEvent } from 'react';

// Адрес запущенного backend
const API = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000';

type User = {
  id: string;
  email: string;
  display_name?: string;
};

type Org = {
  id: string;
  name: string;
  inn?: string | null;
  role: string;
};

type Doc = {
  id: string;
  original_name: string;
  ext: string;
  size_bytes: number;
  status: string;
  analysis_requested?: boolean;
  created_at: string;
  pages_or_paras?: number | null;
  error?: string | null;
};

type Fragment = {
  text: string;
  source: string;
  location_kind: string;
  page_or_para: number;
  clause?: string | null;
};

type Impact = { areas: string[]; consequences: string };

type Finding = {
  title: string;
  reference: string;
  requirement_text: string;
  source_url: string;
  status: string;
  explanation: string;
  matches: Fragment[];
  related_fragments: Fragment[];
  impact?: Impact | null;
  problems: string[];
  recommendations: string[];
};

type DocumentCheck = {
  category: string;
  status: string;
  title: string;
  explanation: string;
  evidence: Fragment[];
  impact?: Impact | null;
  source_url?: string | null;
  requirement_text?: string | null;
};

type DocumentReport = {
  document_id: string;
  document_name: string;
  checked_at: string;
  normative_basis_verified_on?: string | null;
  scope: string;
  model: string;
  extracted_fragments: number;
  summary: Record<string, number>;
  findings: Finding[];
  document_type?: string | null;
  topic?: string | null;
  document_summary?: string | null;
  review_summary?: Record<string, number>;
  document_checks?: DocumentCheck[];
  regulatory_review?: {
    changes: { title: string; provision: string; action: string; impact?: Impact | null; evidence: Fragment[] }[];
    effective_from?: string | null;
    effective_evidence?: Fragment[];
    source_url?: string | null;
    historical: boolean;
  } | null;
};

type Member = {
  user_id: string;
  email: string;
  display_name?: string;
  role: string;
};

const roles = ['OWNER', 'ORG_ADMIN', 'COMPLIANCE_MANAGER', 'EMPLOYEE', 'VIEWER'];

const roleNames: Record<string, string> = {
  OWNER: 'Владелец',
  ORG_ADMIN: 'Администратор',
  COMPLIANCE_MANAGER: 'Комплаенс-менеджер',
  EMPLOYEE: 'Сотрудник',
  VIEWER: 'Наблюдатель',
};

// Универсальная функция запросов к backend
async function api(
  path: string,
  token: string,
  options: RequestInit = {}
) {
  const headers = new Headers(options.headers || {});

  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }

  if (options.body && !(options.body instanceof FormData)) {
    headers.set('Content-Type', 'application/json');
  }

  const response = await fetch(API + path, {
    ...options,
    headers,
  });

  if (!response.ok) {
    let msg = `Ошибка ${response.status}`;

    try {
      const data = await response.json();
      msg =
        typeof data.detail === 'string'
          ? data.detail
          : JSON.stringify(data.detail || data);
    } catch {
      // Если сервер не вернул JSON, оставляем стандартную ошибку
    }

    throw new Error(msg);
  }

  if (response.status === 204) {
    return null;
  }

  const contentType = response.headers.get('content-type') || '';

  return contentType.includes('application/json')
    ? response.json()
    : response.blob();
}

function App() {
  const [token, setToken] = useState(
    localStorage.getItem('rr_token') || ''
  );

  const loadPublications = useCallback((query: string) => api(`/api/requirements/official?${query}`, token), [token]);

  const [user, setUser] = useState<User | null>(null);
  const [orgs, setOrgs] = useState<Org[]>([]);
  const [org, setOrg] = useState<Org | null>(null);
  const orgId = org?.id;
  const loadPublicationImpact = useCallback((publicationId: string, offset: number) => {
    const params = new URLSearchParams({ org_id: orgId || '', offset: String(offset) });
    return api(`/api/requirements/official/${encodeURIComponent(publicationId)}/impact?${params}`, token);
  }, [orgId, token]);

  const [page, setPage] = useState('overview');
  const [docs, setDocs] = useState<Doc[]>([]);
  const [members, setMembers] = useState<Member[]>([]);
  const [report, setReport] = useState<DocumentReport | null>(null);

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const [authMode, setAuthMode] = useState<'login' | 'register'>(
    'login'
  );

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [displayName, setDisplayName] = useState('');

  const [orgName, setOrgName] = useState('');
  const [inn, setInn] = useState('');

  const [memberEmail, setMemberEmail] = useState('');
  const [memberRole, setMemberRole] = useState('VIEWER');

  const [search, setSearch] = useState('');

  const currentRole = org?.role || '';
  const canManage = ['OWNER', 'ORG_ADMIN'].includes(currentRole);
  const canUpload = ['OWNER', 'ORG_ADMIN', 'COMPLIANCE_MANAGER', 'EMPLOYEE'].includes(currentRole);
  const canAnalyze = ['OWNER', 'ORG_ADMIN', 'COMPLIANCE_MANAGER', 'EMPLOYEE'].includes(currentRole);
  const canDelete = ['OWNER', 'ORG_ADMIN', 'COMPLIANCE_MANAGER'].includes(currentRole);
  const canViewTeam = ['OWNER', 'ORG_ADMIN', 'COMPLIANCE_MANAGER'].includes(currentRole);
  const assignableRoles =
    currentRole === 'OWNER' ? roles : ['COMPLIANCE_MANAGER', 'EMPLOYEE', 'VIEWER'];
  const canManageMember = (m: Member) =>
    currentRole === 'OWNER' ||
    (currentRole === 'ORG_ADMIN' && !['OWNER', 'ORG_ADMIN'].includes(m.role));

  // Выполнение запросов с обработкой ошибок
  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError('');
    setNotice('');

    try {
      await fn();
    } catch (e) {
      setError(
        e instanceof Error ? e.message : 'Неизвестная ошибка'
      );
    } finally {
      setBusy(false);
    }
  };

  // Загрузка информации о пользователе
  const loadMe = async (t: string) => {
    const data = await api('/api/auth/me', t);

    setUser(data.user);
    setOrgs(data.organizations || []);
    setOrg(data.organizations?.[0] || null);
  };

  // Проверка авторизации при открытии приложения
  useEffect(() => {
    if (token) {
      run(async () => {
        try {
          await loadMe(token);
        } catch {
          localStorage.removeItem('rr_token');
          setToken('');
          setUser(null);
        }
      });
    }
  }, []);

  // Загрузка документов и участников организации
  useEffect(() => {
    if (token && org) {
      run(async () => {
        const d = await api(
          `/api/documents?org_id=${encodeURIComponent(org.id)}`,
          token
        );
        setDocs(d);

        if (canViewTeam) {
          const m = await api(`/api/orgs/${org.id}/members`, token);
          setMembers(m);
        } else {
          setMembers([]);
        }
      });
    }
  }, [token, org?.id, org?.role]);

  // Автоматическое обновление статуса документов, для которых запущен AI-анализ
  const processingDocIds = docs
    .filter((d) => d.analysis_requested && (d.status === 'pending' || d.status === 'processing'))
    .map((d) => d.id)
    .join(',');

  useEffect(() => {
    if (!token || !org || !processingDocIds) return;

    const timer = window.setInterval(async () => {
      try {
        const latest = await api(`/api/documents?org_id=${encodeURIComponent(org.id)}`, token);
        setDocs(latest);
      } catch {
        // Временная ошибка обновления не должна прерывать работу интерфейса.
      }
    }, 2500);

    return () => window.clearInterval(timer);
  }, [token, org?.id, processingDocIds]);

  // Регистрация и вход
  async function auth(e: FormEvent) {
    e.preventDefault();

    await run(async () => {
      const path =
        authMode === 'register'
          ? '/api/auth/register'
          : '/api/auth/login';

      const body =
        authMode === 'register'
          ? { email, password, display_name: displayName }
          : { email, password };

      const data = await api(path, '', {
        method: 'POST',
        body: JSON.stringify(body),
      });

      localStorage.setItem('rr_token', data.token);
      setToken(data.token);

      await loadMe(data.token);

      setNotice('Вы успешно вошли в РегРадар');
    });
  }

  // Выход из аккаунта
  async function logout() {
    await run(async () => {
      try {
        await api('/api/auth/logout', token, {
          method: 'POST',
        });
      } finally {
        localStorage.removeItem('rr_token');
        setToken('');
        setUser(null);
        setOrg(null);
        setOrgs([]);
        setDocs([]);
        setMembers([]);
      }
    });
  }

  // Создание организации
  async function createOrg(e: FormEvent) {
    e.preventDefault();

    await run(async () => {
      const created = await api('/api/orgs', token, {
        method: 'POST',
        body: JSON.stringify({
          name: orgName,
          inn,
        }),
      });

      const list = await api('/api/orgs', token);

      setOrgs(list);
      setOrg(created);
      setOrgName('');
      setInn('');

      setNotice('Организация создана');
    });
  }

  // Загрузка документа
  async function upload(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();

    const form = e.currentTarget;
    const input = form.elements.namedItem('file') as HTMLInputElement;
    const file = input.files?.[0];

    if (!file || !org) {
      return;
    }

    await run(async () => {
      const fd = new FormData();
      fd.append('file', file);

      await api(
        `/api/documents/upload?org_id=${encodeURIComponent(org.id)}`,
        token,
        {
          method: 'POST',
          body: fd,
        }
      );

      const d = await api(
        `/api/documents?org_id=${org.id}`,
        token
      );

      setDocs(d);
      form.reset();

      setNotice('Документ загружен. Чтобы начать AI-анализ, нажмите «Запустить анализ» в строке документа.');
    });
  }

  // Обновление документов и участников
  async function refresh() {
    if (!org) {
      return;
    }

    await run(async () => {
      setDocs(
        await api(`/api/documents?org_id=${org.id}`, token)
      );

      setMembers(
        await api(`/api/orgs/${org.id}/members`, token)
      );
    });
  }

  // Запуск AI-анализа ранее загруженного документа
  async function startAnalysis(d: Doc) {
    await run(async () => {
      const updated = await api(`/api/documents/${d.id}/analysis`, token, {
        method: 'POST',
      });
      setDocs((current) => current.map((item) => item.id === d.id ? updated : item));
      setNotice(`Анализ документа «${d.original_name}» запущен. Статус будет обновляться автоматически.`);
    });
  }

  // Получение готового отчёта
  async function openReport(d: Doc) {
    await run(async () => {
      const data = await api(`/api/documents/${d.id}/report`, token);
      setReport(data);
    });
  }

  // Удаление документа
  async function removeDoc(id: string) {
    if (!confirm('Удалить документ?')) {
      return;
    }

    await run(async () => {
      await api(`/api/documents/${id}`, token, {
        method: 'DELETE',
      });

      setDocs(
        await api(
          `/api/documents?org_id=${org!.id}`,
          token
        )
      );

      setNotice('Документ удалён');
    });
  }

  // Скачивание документа
  async function downloadDoc(d: Doc) {
    await run(async () => {
      const blob = await api(
        `/api/documents/${d.id}/download`,
        token
      );

      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');

      a.href = url;
      a.download = d.original_name;
      a.click();

      URL.revokeObjectURL(url);
    });
  }

  // Добавление участника
  async function addMember(e: FormEvent) {
    e.preventDefault();

    if (!org) {
      return;
    }

    await run(async () => {
      await api(`/api/orgs/${org.id}/members`, token, {
        method: 'POST',
        body: JSON.stringify({
          email: memberEmail,
          role: memberRole,
        }),
      });

      setMembers(
        await api(`/api/orgs/${org.id}/members`, token)
      );

      setMemberEmail('');
      setNotice('Участник добавлен');
    });
  }

  // Изменение роли участника
  async function changeRole(m: Member, role: string) {
    await run(async () => {
      await api(
        `/api/orgs/${org!.id}/members/${m.user_id}`,
        token,
        {
          method: 'PATCH',
          body: JSON.stringify({ role }),
        }
      );

      setMembers(
        await api(`/api/orgs/${org!.id}/members`, token)
      );
    });
  }

  // Удаление участника
  async function removeMember(m: Member) {
    if (!confirm(`Удалить ${m.email} из организации?`)) {
      return;
    }

    await run(async () => {
      await api(
        `/api/orgs/${org!.id}/members/${m.user_id}`,
        token,
        {
          method: 'DELETE',
        }
      );

      setMembers(
        await api(`/api/orgs/${org!.id}/members`, token)
      );
    });
  }

  // Экран входа и регистрации
  if (!token || !user) {
    return (
      <div className="auth-wrap">
        <div className="auth-card">
          <div className="brand-mark">Р</div>

          <p className="eyebrow card1" >REGULATORY RADAR</p>
          <h1>РегРадар</h1>

          <p className="muted">
            Контроль нормативных документов в одном пространстве
          </p>

          <div className="tabs">
            <button
              className={authMode === 'login' ? 'active' : ''}
              onClick={() => setAuthMode('login')}
            >
              Вход
            </button>

            <button
              className={authMode === 'register' ? 'active' : ''}
              onClick={() => setAuthMode('register')}
            >
              Регистрация
            </button>
          </div>

          <form onSubmit={auth} className="stack">
            {authMode === 'register' && (
              <label>
                Ваше имя
                <input
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  placeholder="Имя Фамилия"
                />
              </label>
            )}

            <label>
              Email
              <input
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="name@company.ru"
              />
            </label>

            <label>
              Пароль
              <input
                type="password"
                required
                minLength={6}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Не менее 6 символов"
              />
            </label>

            <button className="primary full" disabled={busy}>
              {busy
                ? 'Подождите…'
                : authMode === 'login'
                  ? 'Войти в систему'
                  : 'Создать аккаунт'}
            </button>
          </form>

          {error && <p className="alert">{error}</p>}

          <p className="tiny muted">
            Данные хранятся в вашем локальном экземпляре РегРадара.
          </p>
        </div>
      </div>
    );
  }

  const nav = [
    ['overview', 'Обзор', '⌂'],
    ['documents', 'Документы', '▤'],
    ['monitoring', 'Изменения', '≡'],
    ['team', 'Команда', '♧'],
    ['profile', 'Профиль', '○'],
  ].filter(([id]) => id !== 'team' || canViewTeam);

  const filtered = docs.filter((d) =>
    d.original_name.toLowerCase().includes(search.toLowerCase())
  );

  // Основной интерфейс
  return (
    <div className="layout">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark small">Р</div>

          <div>
            <b>РегРадар</b>
            <small>REGULATORY RADAR</small>
          </div>
        </div>

        <div className="org-switch">
          <span>РАБОЧЕЕ ПРОСТРАНСТВО</span>

          <select
            value={org?.id || ''}
            onChange={(e) =>
              setOrg(
                orgs.find((o) => o.id === e.target.value) || null
              )
            }
          >
            {orgs.map((o) => (
              <option key={o.id} value={o.id}>
                {o.name}
              </option>
            ))}
          </select>
        </div>

        <nav>
          {nav.map(([id, label, icon]) => (
            <button
              key={id}
              className={page === id ? 'selected' : ''}
              onClick={() => setPage(id)}
            >
              <span>{icon}</span>
              {label}
            </button>
          ))}
        </nav>

        <div className="sidebar-bottom">
          <div className="avatar">
            {(user.display_name || user.email)
              .slice(0, 1)
              .toUpperCase()}
          </div>

          <div className="user-mini">
            <b>{user.display_name || user.email}</b>
            <small>
              {roleNames[org?.role || ''] || 'Пользователь'}
            </small>
          </div>

          <button
            className="logout"
            onClick={logout}
            title="Выйти"
          >
            ↗
          </button>
        </div>
      </aside>

      <main className="main">
        <header className="topbar">
          <div>
            <span className="eyebrow">РАБОЧАЯ ПАНЕЛЬ</span>

            <h2>
              {page === 'overview'
                ? 'Обзор'
                : page === 'documents'
                  ? 'Документы'
                  : page === 'monitoring'
                    ? 'Нормативные изменения'
                    : page === 'team'
                    ? 'Команда организации'
                    : 'Профиль'}
            </h2>
          </div>

          <div className="top-actions">
            <span className="connection">
              <i />
              Система активна
            </span>

            <button className="outline" onClick={refresh}>
              Обновить данные
            </button>
          </div>
        </header>

        {error && <div className="alert banner">{error}</div>}
        {notice && <div className="success banner">{notice}</div>}

        {!org ? (
          <section className="panel create-org">
            <div className="eyebrow">НАЧАЛО РАБОТЫ</div>

            <h2>Создайте рабочее пространство</h2>

            <p className="muted">
              Организация объединяет документы и участников команды.
            </p>

            <form className="form-grid" onSubmit={createOrg}>
              <label>
                Название организации
                <input
                  required
                  minLength={2}
                  value={orgName}
                  onChange={(e) => setOrgName(e.target.value)}
                  placeholder="ООО «Компания»"
                />
              </label>

              <label>
                ИНН <span className="muted">(необязательно)</span>
                <input
                  value={inn}
                  onChange={(e) => setInn(e.target.value)}
                  placeholder="1234567890"
                />
              </label>

              <button className="primary" disabled={busy}>
                Создать организацию
              </button>
            </form>

            {orgs.length > 0 && (
              <p className="muted">
                Выберите организацию в боковом меню.
              </p>
            )}
          </section>
        ) : page === 'overview' ? (
          <>
            <section className="welcome">
              <div>
                <p className="eyebrow">ВАШ ЦЕНТР КОНТРОЛЯ</p>

                <h1>
                  Добро пожаловать,
                  <br />
                  <em>
                    {user.display_name || user.email.split('@')[0]}
                  </em>
                </h1>

                <p>
                  Все документы и участники организации — в одном месте.
                </p>
              </div>

              <div className="welcome-art">
                RR<span>◌</span>
              </div>
            </section>

            <div className="stats">
              <div className="stat">
                <span>ДОКУМЕНТЫ</span>
                <strong>{docs.length}</strong>
                <small>В рабочем пространстве</small>
              </div>

              <div className="stat">
                <span>УЧАСТНИКИ</span>
                <strong>{members.length}</strong>
                <small>В команде организации</small>
              </div>

              <div className="stat">
                <span>ОЖИДАЮТ ОБРАБОТКИ</span>
                <strong>
                  {
                    docs.filter(
                      (d) =>
                        d.status === 'pending' ||
                        d.status === 'processing'
                    ).length
                  }
                </strong>
                <small>Статус документов</small>
              </div>
            </div>

            <section className="panel">
              <div className="section-head">
                <div>
                  <p className="eyebrow">ПОСЛЕДНИЕ ФАЙЛЫ</p>
                  <h3>Документы организации</h3>
                </div>

                <button
                  className="outline"
                  onClick={() => setPage('documents')}
                >
                  Все документы →
                </button>
              </div>

              <DocTable
                docs={docs.slice(0, 5)}
                download={downloadDoc}
                remove={removeDoc}
                canDelete={canDelete}
                canAnalyze={canAnalyze}
                startAnalysis={startAnalysis}
                openReport={openReport}
              />
            </section>
          </>
        ) : page === 'monitoring' ? (
          <OfficialPublications
            key={orgId}
            load={loadPublications}
            loadImpact={orgId ? loadPublicationImpact : undefined}
          />
        ) : page === 'documents' ? (
          <section className="panel">
            <div className="section-head">
              <div>
                <p className="eyebrow">ФАЙЛОВОЕ ХРАНИЛИЩЕ</p>
                <h3>Документы</h3>
                <p className="muted">
                  Загружайте и храните нормативные документы организации.
                </p>
              </div>

              <span className="count">
                {docs.length} файла(ов)
              </span>
            </div>

            {canUpload && (
              <form className="upload" onSubmit={upload}>
                <label className="file-label">
                  Выберите PDF или DOCX

                  <input
                    name="file"
                    type="file"
                    accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                    required
                  />
                </label>

                <button className="primary" disabled={busy}>
                  ＋ Загрузить документ
                </button>

                <small>Максимальный размер — 15 МБ</small>
              </form>
            )}

            <div className="toolbar">
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Поиск по названию документа…"
              />

              <span className="muted">
                {filtered.length} найдено
              </span>
            </div>

            <DocTable
              docs={filtered}
              download={downloadDoc}
              remove={removeDoc}
              canDelete={canDelete}
              canAnalyze={canAnalyze}
              startAnalysis={startAnalysis}
              openReport={openReport}
            />
          </section>
        ) : page === 'team' ? (
          <section className="panel">
            <div className="section-head">
              <div>
                <p className="eyebrow">СОВМЕСТНАЯ РАБОТА</p>
                <h3>Участники организации</h3>
                <p className="muted">
                  Управление доступом и ролями пользователей.
                </p>
              </div>

              <span className="count">
                {members.length} участников
              </span>
            </div>

            {canManage ? (
              <form className="member-form" onSubmit={addMember}>
                <input
                  type="email"
                  required
                  placeholder="Email зарегистрированного пользователя"
                  value={memberEmail}
                  onChange={(e) => setMemberEmail(e.target.value)}
                />

                <select
                  value={memberRole}
                  onChange={(e) => setMemberRole(e.target.value)}
                >
                  {assignableRoles.map((r) => (
                    <option value={r} key={r}>
                      {roleNames[r]}
                    </option>
                  ))}
                </select>

                <button className="primary">
                  Добавить участника
                </button>
              </form>
            ) : (
              <p className="hint">
                Управлять участниками может только администратор организации.
              </p>
            )}

            <div className="member-list">
              {members.map((m) => (
                <div className="member-row" key={m.user_id}>
                  <div className="avatar pale">
                    {(m.display_name || m.email)
                      .slice(0, 1)
                      .toUpperCase()}
                  </div>

                  <div className="member-info">
                    <b>{m.display_name || m.email}</b>
                    <small>{m.email}</small>
                  </div>

                  {canManage && canManageMember(m) ? (
                    <>
                      <select
                        value={m.role}
                        onChange={(e) =>
                          changeRole(m, e.target.value)
                        }
                      >
                        {assignableRoles.map((r) => (
                          <option value={r} key={r}>
                            {roleNames[r]}
                          </option>
                        ))}
                      </select>

                      <button
                        className="danger-link"
                        onClick={() => removeMember(m)}
                      >
                        Удалить
                      </button>
                    </>
                  ) : (
                    <span className="role-pill">
                      {roleNames[m.role]}
                    </span>
                  )}
                </div>
              ))}
            </div>
          </section>
        ) : (
          <section className="panel profile">
            <div className="avatar large">
              {(user.display_name || user.email)
                .slice(0, 1)
                .toUpperCase()}
            </div>

            <p className="eyebrow">ЛИЧНЫЙ КАБИНЕТ</p>

            <h3>{user.display_name || 'Пользователь'}</h3>
            <p className="muted">{user.email}</p>

            <div className="profile-details">
              <span>Организация</span>
              <b>{org.name}</b>

              <span>Ваша роль</span>
              <b>{roleNames[org.role] || org.role}</b>

              <span>ИНН</span>
              <b>{org.inn || 'Не указан'}</b>
            </div>

            <button className="outline" onClick={logout}>
              Выйти из аккаунта
            </button>
          </section>
        )}

        {report && <ReportModal report={report} onClose={() => setReport(null)} />}

        <footer>
          РегРадар · Контроль нормативных документов
          <span>Локальная версия продукта</span>
        </footer>
      </main>
    </div>
  );
}

// Таблица документов
function DocTable({
  docs,
  download,
  remove,
  canDelete,
  canAnalyze,
  startAnalysis,
  openReport,
}: {
  docs: Doc[];
  download: (d: Doc) => void;
  remove: (id: string) => void;
  canDelete: boolean;
  canAnalyze: boolean;
  startAnalysis: (d: Doc) => void;
  openReport: (d: Doc) => void;
}) {
  if (!docs.length) {
    return (
      <div className="empty">
        <span>▤</span>
        <b>Пока нет документов</b>
        <small>Загруженные файлы появятся здесь.</small>
      </div>
    );
  }

  const names: Record<string, string> = {
    pending: 'Ожидает',
    processing: 'В обработке',
    ready: 'Готов',
    failed: 'Ошибка',
  };

  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Название</th>
            <th>Формат</th>
            <th>Размер</th>
            <th>Статус</th>
            <th>Дата загрузки</th>
            <th>Действия</th>
          </tr>
        </thead>

        <tbody>
          {docs.map((d) => (
            <tr key={d.id}>
              <td>{d.original_name}</td>
              <td>{d.ext}</td>
              <td>{(d.size_bytes / 1024).toFixed(1)} КБ</td>

              <td>
                <span className={`status ${d.status}`}>
                  {names[d.status] || d.status}
                </span>
              </td>

              <td>
                {new Date(d.created_at).toLocaleDateString('ru-RU')}
              </td>

              <td className="actions">
                <button
                  onClick={() => download(d)}
                  title="Скачать"
                >
                  ↓
                </button>

                {canAnalyze && (!d.analysis_requested || d.status === 'failed') && (
                  <button
                    className="analysis-action"
                    onClick={() => startAnalysis(d)}
                    title="Запустить или повторить AI-анализ"
                  >
                    Анализ
                  </button>
                )}

                {canAnalyze && d.analysis_requested && (d.status === 'pending' || d.status === 'processing') && (
                  <span className="analysis-wait">Анализируется…</span>
                )}

                {d.analysis_requested && d.status === 'ready' && (
                  <button
                    className="analysis-action"
                    onClick={() => openReport(d)}
                    title="Открыть отчёт анализа"
                  >
                    Отчёт
                  </button>
                )}

                {canDelete && (
                  <button
                    onClick={() => remove(d.id)}
                    title="Удалить"
                  >
                    ×
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function FragmentQuotes({ fragments, title }: { fragments: Fragment[]; title: string }) {
  if (!fragments.length) return null;
  const locations: Record<string, string> = { page: 'стр.', paragraph: 'абзац', table: 'таблица' };
  return (
    <div className="fragment-quotes">
      <b>{title}</b>
      {fragments.map((fragment, index) => (
        <figure key={index}>
          <blockquote>{fragment.text}</blockquote>
          <figcaption>
            {fragment.source} · {locations[fragment.location_kind] || fragment.location_kind} {fragment.page_or_para}
            {fragment.clause && ` · п. ${fragment.clause}`}
          </figcaption>
        </figure>
      ))}
    </div>
  );
}

function ImpactDetails({ impact }: { impact?: Impact | null }) {
  if (!impact) return null;
  return (
    <div className="finding-impact">
      <b>Возможное влияние на организацию</b>
      <p>{impact.areas.join(' · ')}</p>
      <p>{impact.consequences}</p>
    </div>
  );
}

function RequirementText({ text }: { text?: string | null }) {
  if (!text?.trim()) return null;
  return (
    <details className="requirement-text">
      <summary>Текст нормы</summary>
      <blockquote>{text}</blockquote>
    </details>
  );
}

function downloadAnalysis(report: DocumentReport) {
  const blob = new Blob([JSON.stringify(report, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = `analysis-${report.document_id}.json`;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function DocumentCheckCard({ check, statusLabel }: { check: DocumentCheck; statusLabel: string }) {
  return (
    <article className="finding-card">
      <div className="finding-title">
        <b>{check.title}</b>
        <span className={`status ${check.status}`}>{statusLabel}</span>
      </div>
      <p>{check.explanation}</p>
      <RequirementText text={check.requirement_text} />
      <FragmentQuotes
        fragments={check.evidence || []}
        title={check.status === 'match' ? 'Фрагменты для сверки' : 'Фрагменты для проверки'}
      />
      <ImpactDetails impact={check.impact} />
      {check.source_url && <a href={check.source_url} target="_blank" rel="noreferrer">Источник</a>}
    </article>
  );
}

function ReportModal({
  report,
  onClose,
}: {
  report: DocumentReport;
  onClose: () => void;
}) {
  const statusNames: Record<string, string> = {
    compliant: 'Соответствует',
    must_change: 'Требует изменений',
    needs_review: 'Требует проверки',
    not_applicable: 'Не применяется',
    insufficient_data: 'Недостаточно данных',
    match: 'Совпадение',
    inconsistency: 'Несоответствие',
  };
  const hasRequirements = Boolean(report.findings?.length);
  const reviewStatuses = ['match', 'needs_review', 'inconsistency'];
  const checks = report.document_checks || [];
  const reviewOrder: Record<string, number> = { needs_review: 0, inconsistency: 1 };
  const actionableChecks = checks.filter((check) => check.status !== 'match')
    .sort((first, second) => (reviewOrder[first.status] ?? 2) - (reviewOrder[second.status] ?? 2));
  const matches = checks.filter((check) => check.status === 'match');
  const totals = hasRequirements
    ? Object.entries(report.summary || {})
    : reviewStatuses.map((status) => [status, checks.filter((check) => check.status === status).length] as const);

  return (
    <div className="report-backdrop" role="presentation" onClick={onClose}>
      <section className="report-modal" role="dialog" aria-modal="true" aria-label="Отчёт анализа" onClick={(e) => e.stopPropagation()}>
        <div className="report-header">
          <div>
            <p className="eyebrow">РЕЗУЛЬТАТ AI-АНАЛИЗА</p>
            <h2>{report.document_name}</h2>
            <p className="muted">Модель: {report.model} · Фрагментов: {report.extracted_fragments}</p>
          </div>
          <div className="report-actions">
            <button className="outline" onClick={() => downloadAnalysis(report)}>Скачать JSON</button>
            <button className="outline" onClick={onClose}>Закрыть</button>
          </div>
        </div>

        {report.document_summary && (
          <div className="report-section">
            <h3>Краткое содержание</h3>
            <p>{report.document_summary}</p>
            {report.document_type && <p><b>Тип документа:</b> {report.document_type}</p>}
            {report.topic && <p><b>Тема:</b> {report.topic}</p>}
          </div>
        )}

        <div className="report-section">
          <h3>{hasRequirements ? 'Итоги проверки требований' : 'Итоги проверки документа'}</h3>
          <div className="report-stats">
            {totals.map(([key, value]) => (
              <div className="report-stat" key={key}>
                <strong>{value}</strong><span>{statusNames[key] || key}</span>
              </div>
            ))}
          </div>
        </div>

        <div className="report-section">
          <h3>Выявленные требования</h3>
          {report.findings?.length ? report.findings.map((item, index) => (
            <article className="finding-card" key={`${item.reference}-${index}`}>
              <div className="finding-title">
                <b>{item.title}</b>
                <span className={`status ${item.status}`}>{statusNames[item.status] || item.status}</span>
              </div>
              <p><b>Источник:</b> {item.reference}</p>
              <p>{item.explanation}</p>
              <RequirementText text={item.requirement_text} />
              <FragmentQuotes
                fragments={item.matches || []}
                title={item.status === 'must_change' ? 'Фрагменты для изменения' : item.status === 'needs_review' ? 'Фрагменты для проверки' : 'Фрагменты, на которых основан вывод'}
              />
              <FragmentQuotes fragments={item.related_fragments || []} title="Похожие фрагменты для дополнительной проверки" />
              <ImpactDetails impact={item.impact} />
              {item.problems?.length > 0 && <><b>Проблемы</b><ul>{item.problems.map((x, i) => <li key={i}>{x}</li>)}</ul></>}
              {item.recommendations?.length > 0 && <><b>Рекомендации</b><ul>{item.recommendations.map((x, i) => <li key={i}>{x}</li>)}</ul></>}
              {item.source_url && <a href={item.source_url} target="_blank" rel="noreferrer">Открыть источник</a>}
            </article>
          )) : <p className="muted">В отчёте нет отдельных выводов по нормативным требованиям.</p>}
        </div>

        {!!checks.length && (
          <div className="report-section">
            <h3>Проверка согласованности документа</h3>
            {actionableChecks.map((check, index) => (
              <DocumentCheckCard key={`${check.title}-${index}`} check={check} statusLabel={statusNames[check.status] || check.status} />
            ))}
            {!!matches.length && (
              <details className="report-matches" key={report.document_id}>
                <summary>
                  <span>Совпадения — {matches.length}</span>
                  <span className="report-matches-action" aria-hidden="true">
                    <span className="report-matches-show">Показать</span>
                    <span className="report-matches-hide">Скрыть</span>
                  </span>
                </summary>
                {matches.map((check, index) => (
                  <DocumentCheckCard key={`${check.title}-${index}`} check={check} statusLabel={statusNames.match} />
                ))}
              </details>
            )}
          </div>
        )}

        <div className="report-footer">Проверено: {new Date(report.checked_at).toLocaleString('ru-RU')} · Область анализа: {report.scope}</div>
      </section>
    </div>
  );
}

// ВАЖНО: этот экспорт должен находиться в самом конце файла
export default App;
