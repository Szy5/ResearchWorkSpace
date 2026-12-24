import type { PaperListItem } from '../api/client'

export const librarySorts = {
  default: '默认 · 最近入库',
  newest: '论文时间 · 新到旧',
  oldest: '论文时间 · 旧到新',
  added: '入库时间 · 新到旧',
  updated: '最近更新',
  title: '标题 A–Z'
}

export type LibraryFilters = {
  q?: string
  is_read?: boolean
  reviewed?: boolean
  year?: string
  category?: string // An empty category means unfiled; undefined means any.
  sort?: keyof typeof librarySorts
}

export function libraryId(paper: PaperListItem) {
  const raw = paper.arxiv_id || paper.slug
  return raw.match(/\b\d{4}\.\d{4,5}(?!\d)/)?.[0] || raw
}

// Modern arXiv IDs encode the initial submission month and a monthly sequence,
// not a publication day. Parsed LaTeX years can even refer to cited papers.
export function paperTime(paper: PaperListItem) {
  const match = libraryId(paper).match(/^(\d{2})(0[1-9]|1[0-2])\.(\d{4,5})$/)
  if (match) {
    const [, yy, month, seq] = match
    return {
      year: `20${yy}`,
      label: `20${yy}-${month}`,
      order: Number(`20${yy}${month}${seq.padStart(5, '0')}`)
    }
  }
  const year = paper.year ? String(paper.year) : ''
  return { year, label: year, order: year ? Number(year) * 10000000 : 0 }
}

function normalize(value: string) {
  return value
    .normalize('NFKC')
    .toLowerCase()
    .replace(/[-‐‑–—_/\s]+/g, ' ')
    .trim()
}

function libraryTerms(query = '') {
  return normalize(
    query.replace(
      /(?:https?:\/\/(?:www\.)?arxiv\.org\/(?:abs|pdf)\/|arxiv:\s*)?(\d{4}\.\d{4,5})(?:v\d+)?(?:\.pdf)?(?:[?#]\S*)?/gi,
      '$1'
    )
  )
    .split(/\s+/)
    .filter(Boolean)
}

export function libraryPreview(paper: PaperListItem, query: string) {
  const terms = libraryTerms(query)
  const preview = paper.summary_preview || ''
  const abstract = paper.abstract || ''
  for (const text of [preview, abstract]) {
    const lower = text.toLowerCase()
    const match = terms.find((term) => lower.includes(term))
    if (match) {
      const start = lower.indexOf(match)
      return start > 55 ? `…${text.slice(start - 25)}` : text
    }
  }
  return preview || abstract
}

export function libraryResults(
  papers: PaperListItem[],
  filters: LibraryFilters
) {
  const terms = libraryTerms(filters.q)
  const { year, category, reviewed, sort = 'default' } = filters
  const matches = []
  for (const paper of papers) {
    if (filters.is_read !== undefined && !!paper.is_read !== filters.is_read)
      continue
    if (reviewed !== undefined && paper.reviewed !== reviewed) continue
    const tags = paper.tags || []
    if (
      category !== undefined &&
      (category ? !tags.includes(category) : tags.length > 0)
    )
      continue
    const date = paperTime(paper)
    if (year && year !== date.year) continue

    let score = 0
    if (terms.length) {
      const title = normalize(paper.title)
      const id = libraryId(paper).toLowerCase()
      const meta = normalize(
        [
          paper.slug,
          id,
          ...tags,
          ...paper.authors,
          paper.summary_preview,
          paper.venue,
          paper.primary_pattern,
          paper.primary_pattern_name,
          date.label,
          paper.year
        ].join(' ')
      )
      const abstract = normalize(paper.abstract || '')
      if (
        !terms.every(
          (term) =>
            title.includes(term) ||
            meta.includes(term) ||
            abstract.includes(term)
        )
      )
        continue
      const phrase = terms.join(' ')
      score =
        title === phrase || id === phrase
          ? 1000
          : title.includes(phrase)
            ? 500
            : 0
      for (const term of terms)
        score += title.includes(term) ? 4 : meta.includes(term) ? 2 : 1
    }
    matches.push({
      paper,
      score,
      date,
      added: Date.parse(paper.created_at || paper.updated_at) || 0
    })
  }
  matches.sort((a, b) => {
    let order = 0
    if (sort === 'default') order = b.score - a.score
    if (sort === 'title')
      order = a.paper.title.localeCompare(b.paper.title, 'zh-CN', {
        numeric: true
      })
    if (sort === 'updated')
      order = Date.parse(b.paper.updated_at) - Date.parse(a.paper.updated_at)
    if (sort === 'newest' || sort === 'oldest') {
      if (Boolean(a.date.order) !== Boolean(b.date.order))
        return a.date.order ? -1 : 1
      order = (a.date.order - b.date.order) * (sort === 'oldest' ? 1 : -1)
    }
    return (
      order || b.added - a.added || a.paper.slug.localeCompare(b.paper.slug)
    )
  })
  return matches.map(({ paper }) => paper)
}
