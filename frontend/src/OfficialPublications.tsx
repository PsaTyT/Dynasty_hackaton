import { useEffect, useState, type FormEvent } from 'react';

type Publication = {
  id: string;
  title: string;
  text?: string;
  source_name: string;
  source_url: string;
  published_at?: string;
  effective_at?: string;
  category?: string;
  applicability?: string;
  status: string;
};

type Feed = {
  items: Publication[];
  has_more: boolean;
  sources: { id: string; name: string; last_status: string | null }[];
};

type ImpactResult = {
  state: 'waiting_for_text' | 'text_unavailable' | 'no_provisions' | 'checking' | 'complete' | 'archived';
  total_documents: number;
  checked_documents: number;
  unreadable_documents: number;
  affected_documents: number;
  has_more: boolean;
  items: {
    id: string;
    original_name: string;
    findings: {
      reference: string;
      source_url: string;
      explanation: string;
      evidence: { text: string; location_kind: string; page_or_para: number; clause?: string | null }[];
    }[];
  }[];
};

type LoadImpact = (publicationId: string, offset: number) => Promise<ImpactResult>;

const statuses: Record<string, string> = {
  new: 'Новое',
  reviewing: 'Изучается',
  processed: 'Обработано',
};
const pageSize = 25;
const impactPageSize = 10;
const locations: Record<string, string> = { page: 'Страница', paragraph: 'Абзац', table: 'Таблица' };

function dateLabel(value?: string) {
  return value ? value.slice(0, 10).split('-').reverse().join('.') : '—';
}

function summaryText(value: string) {
  const template = document.createElement('template');
  template.innerHTML = value;
  return template.content.textContent?.trim() || '';
}

function officialLink(value: string) {
  try {
    const url = new URL(value);
    return ['https:', 'http:'].includes(url.protocol) &&
      ['cbr.ru', 'www.cbr.ru', 'publication.pravo.gov.ru'].includes(url.hostname) ? url.href : null;
  } catch {
    return null;
  }
}

function PublicationImpactPanel({ id, load }: { id: string; load: LoadImpact }) {
  const [offset, setOffset] = useState(0);
  const [result, setResult] = useState<ImpactResult | null>(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    let active = true;
    let timer: number | undefined;
    async function refresh() {
      try {
        const next = await load(id, offset);
        if (!active) return;
        setResult(next);
        if (next.state === 'checking' || next.state === 'waiting_for_text') {
          timer = window.setTimeout(refresh, 10_000);
        }
      } catch {
        if (active) setError(true);
      }
    }
    setResult(null);
    setError(false);
    void refresh();
    return () => { active = false; window.clearTimeout(timer); };
  }, [id, load, offset]);

  let status = 'Загрузка предварительной сверки…';
  if (error) status = 'Не удалось загрузить результаты сверки.';
  else if (result?.state === 'waiting_for_text') status = 'Сервер ещё загружает текст публикации.';
  else if (result?.state === 'text_unavailable') status = 'Пока нет читаемого текста акта для сверки.';
  else if (result?.state === 'no_provisions') status = 'Из текста не удалось выделить отдельные положения для сверки.';
  else if (result?.state === 'checking') status = `Проверено документов: ${result.checked_documents} из ${result.total_documents}. Сверка продолжается.`;
  else if (result?.state === 'archived') status = 'Для этой публикации показаны сохранённые результаты. Новые проверки запускаются для актов за последние 90 дней.';
  else if (result?.state === 'complete') {
    if (!result.total_documents) status = 'В организации пока нет загруженных документов.';
    else if (result.affected_documents) status = `Потенциально затронуто документов: ${result.affected_documents}.`;
    else if (!result.checked_documents) status = 'Сверка пока недоступна для загруженных документов.';
    else status = 'В проверенных документах подходящих пунктов не найдено.';
  }

  return (
    <section aria-label="Затронутые документы">
      <p><b>Потенциально затронутые документы</b></p>
      <p className="muted" role="status">{status}</p>
      {!!result?.unreadable_documents && <p className="muted">Не удалось прочитать документов: {result.unreadable_documents}.</p>}
      {result?.items.map((item) => (
        <article className="finding-card" key={item.id}>
          <b>{item.original_name}</b>
          {item.findings.map((finding, index) => {
            const source = officialLink(finding.source_url);
            return (
              <div className="fragment-quotes" key={index}>
                <b>{source ? <a href={source} target="_blank" rel="noreferrer">{finding.reference}</a> : finding.reference}</b>
                <p>{finding.explanation}</p>
                {finding.evidence.map((fragment, evidenceIndex) => (
                  <figure key={evidenceIndex}>
                    <blockquote>{fragment.text}</blockquote>
                    <figcaption>
                      {locations[fragment.location_kind]} {fragment.page_or_para}
                      {fragment.clause && ` · п. ${fragment.clause}`}
                    </figcaption>
                  </figure>
                ))}
              </div>
            );
          })}
        </article>
      ))}
      {result && (offset > 0 || result.has_more) && (
        <div className="publication-pages">
          <button className="outline" disabled={!offset} onClick={() => setOffset(offset - impactPageSize)}>Назад</button>
          <button className="outline" disabled={!result.has_more} onClick={() => setOffset(offset + impactPageSize)}>Далее</button>
        </div>
      )}
    </section>
  );
}

function PublicationDetails({ item, loadImpact }: { item: Publication; loadImpact?: LoadImpact }) {
  const [open, setOpen] = useState(false);
  const link = officialLink(item.source_url);
  return (
    <details onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary><b>{item.title}</b></summary>
      {item.text && <p>{summaryText(item.text)}</p>}
      {item.category && <p>Категория — {item.category}</p>}
      {item.applicability && <p>Применимость — {item.applicability}</p>}
      {link && <a href={link} target="_blank" rel="noreferrer">Открыть публикацию</a>}
      {open && loadImpact && <PublicationImpactPanel id={item.id} load={loadImpact} />}
    </details>
  );
}

export default function OfficialPublications({ load, loadImpact }: {
  load: (query: string) => Promise<Feed>; loadImpact?: LoadImpact;
}) {
  const [query, setQuery] = useState('');
  const [offset, setOffset] = useState(0);
  const [revision, setRevision] = useState(0);
  const [feed, setFeed] = useState<Feed | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const params = new URLSearchParams(query);
    params.set('limit', String(pageSize));
    params.set('offset', String(offset));
    let active = true;
    setLoading(true);
    setError('');
    load(params.toString()).then((data) => {
      if (active) setFeed(data);
    }).catch(() => {
      if (active) setError('Не удалось загрузить нормативные изменения.');
    }).finally(() => {
      if (active) setLoading(false);
    });
    return () => { active = false; };
  }, [load, query, offset, revision]);

  function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const params = new URLSearchParams();
    for (const [key, value] of data) {
      if (typeof value === 'string' && value.trim()) params.set(key, value.trim());
    }
    setOffset(0);
    setQuery(params.toString());
    setRevision((value) => value + 1);
  }

  const unavailable = feed?.sources.filter((source) => source.last_status === 'error') ?? [];
  return (
    <section className="panel official-publications">
      <div className="section-head">
        <div>
          <h3>Официальные публикации</h3>
          <p className="muted">Банк России и Официальный интернет-портал правовой информации</p>
        </div>
        <button className="outline" onClick={() => setRevision((value) => value + 1)}>Обновить список</button>
      </div>
      <form className="form-grid" onSubmit={search}>
        <label>Поиск<input name="q" maxLength={200} placeholder="Название или номер акта" /></label>
        <label>Источник<select name="source">
          <option value="">Все источники</option>
          {feed?.sources.map((source) => <option key={source.id} value={source.id}>{source.name}</option>)}
        </select></label>
        <label>Опубликовано с<input type="date" name="published_from" /></label>
        <label>Опубликовано по<input type="date" name="published_to" /></label>
        <label>Статус<select name="status">
          <option value="">Все статусы</option>
          {Object.entries(statuses).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select></label>
        <button className="primary">Найти</button>
      </form>
      {!!unavailable.length && <p className="alert" role="status">
        Не удалось обновить источники. {unavailable.map((source) => source.name).join(', ')}.
        Показаны ранее полученные публикации.
      </p>}
      {loading ? <p role="status">Загрузка публикаций…</p> : error ? <p className="alert" role="alert">{error}</p> :
        feed?.items.length ? (
          <div className="table-wrap">
            <table>
              <thead><tr><th>Публикация</th><th>Источник</th><th>Опубликовано</th><th>Вступает в силу</th><th>Статус</th></tr></thead>
              <tbody>{feed.items.map((item) => (
                <tr key={item.id}>
                  <td>
                    <PublicationDetails item={item} loadImpact={loadImpact} />
                  </td>
                  <td>{item.source_name}</td>
                  <td>{dateLabel(item.published_at)}</td>
                  <td>{dateLabel(item.effective_at)}</td>
                  <td><span className="status">{statuses[item.status] || item.status}</span></td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        ) : <p className="muted">{query ? 'По этим фильтрам публикаций нет.' : 'Публикаций пока нет. Сервер проверяет официальные ленты по расписанию.'}</p>}
      {!loading && !error && (offset > 0 || feed?.has_more) && (
        <div className="publication-pages">
          <button className="outline" disabled={!offset} onClick={() => setOffset(offset - pageSize)}>Назад</button>
          <span>Страница {offset / pageSize + 1}</span>
          <button className="outline" disabled={!feed?.has_more} onClick={() => setOffset(offset + pageSize)}>Далее</button>
        </div>
      )}
    </section>
  );
}
