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

const statuses: Record<string, string> = {
  new: 'Новое',
  reviewing: 'Изучается',
  processed: 'Обработано',
};
const pageSize = 25;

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

export default function OfficialPublications({ load }: { load: (query: string) => Promise<Feed> }) {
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
                    <details>
                      <summary><b>{item.title}</b></summary>
                      {item.text && <p>{summaryText(item.text)}</p>}
                      {item.category && <p>Категория — {item.category}</p>}
                      {item.applicability && <p>Применимость — {item.applicability}</p>}
                      {officialLink(item.source_url) && (
                        <a href={officialLink(item.source_url)!} target="_blank" rel="noreferrer">Открыть публикацию</a>
                      )}
                    </details>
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
