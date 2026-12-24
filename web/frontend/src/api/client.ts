export type PaperListItem = {
  arxiv_id?: string
  created_at?: string
  summary_preview?: string
  tags?: string[]
  slug: string
  title: string
  authors: string[]
  abstract: string
  year: number | null
  venue: string
  is_read?: boolean
  reviewed: boolean
  updated_at: string
  has_summary: boolean
  has_prior_works: boolean
  has_sci_pattern: boolean
  primary_pattern: string
  primary_pattern_name: string
  wechat_published_at?: string | null
}

export type PaperMetaDTO = {
  title: string
  authors: string[]
  abstract: string
  year: number | null
  venue: string
  arxiv_id: string
  url?: string
  code_url?: string
  tags: string[]
  is_read?: boolean
  reviewed: boolean
  meta_reviewed: boolean
  prior_works_reviewed: boolean
  added_date: string
  blog_html_path: string | null
  blog_html_generated_at: string | null
}

export type LintSourceHint = {
  path: string
  line_start: number
  line_end?: number | null
}

export type LintFinding = {
  code: string
  severity: 'error' | 'warn' | 'info'
  title: string
  detail: string
  action_target: 'summary' | 'meta' | 'prior_works' | 'source' | 'none'
  source_hint?: LintSourceHint | null
}

export type PaperLintReport = {
  status: 'pass' | 'warn' | 'error'
  score: number
  passed_checks: string[]
  findings: LintFinding[]
  stats: Record<string, number>
}

export type SourceLine = {
  line: number
  text: string
}

export type SourceSnippet = {
  path: string
  line_start: number
  line_end: number
  highlight_start: number
  highlight_end: number
  total_lines: number
  lines: SourceLine[]
}

export type AgentUsage = {
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
  cached_tokens: number
  cache_write_tokens: number
  llm_calls: number
  tool_calls: number
}

export type QACitation = {
  raw_tag: string
  path: string
  line_start: number
  line_end: number
}

export type QAToolTrace = {
  step: number
  name: string
  arguments: Record<string, unknown>
  output_chars: number
}

export type QASession = {
  session_id: string
  title: string
  created_at: string
  updated_at: string
}

export type QAExchange = {
  exchange_id: string
  session_id?: string
  question: string
  selected_excerpt?: string | null
  answer: string
  citations: QACitation[]
  tool_history: QAToolTrace[]
  usage: AgentUsage
  trace_id?: string | null
  model: string
  created_at: string
}

export type PaperQAHistory = {
  slug: string
  exchanges: QAExchange[]
  sessions?: QASession[]
}

export type PaperDetail = {
  slug: string
  updated_at: string
  meta: PaperMetaDTO
  summary: string
  prior_works: PriorWorksPayload | null
  sci_pattern: Record<string, unknown> | null
  references_count: number
  figures_count: number
  sections_count: number
  has_pdf?: boolean
  lint?: PaperLintReport | null
}

export type PriorWorksPayload = {
  prior_works: Array<{
    title: string
    authors: string
    year: number | null
    arxiv_id: string
    role: string
    relationship_sentence: string
  }>
  synthesis_narrative: string
}

export type JobStep = {
  key: string
  label: string
  status: 'pending' | 'running' | 'succeeded' | 'failed' | 'skipped' | 'cancelled'
  external: string | null
  detail: string | null
  started_at: string | null
  finished_at: string | null
}

export type JobEvent = {
  seq: number
  type: string
  timestamp: string
  data: Record<string, unknown>
}

export type JobResponse = {
  job_id: string
  slug: string
  target: string
  status: 'pending' | 'running' | 'succeeded' | 'failed' | 'cancelled'
  created_at: string
  started_at: string | null
  finished_at: string | null
  error: string | null
  result: Record<string, unknown> | null
  progress: string | null
  steps?: JobStep[]
  events?: JobEvent[]
  usage?: AgentUsage | null
}

export type WeChatPackage = {
  slug: string
  title: string
  digest: string
  author: string | null
  source_title: string
  cover_source: 'generated' | 'uploaded'
  cover_figure: string | null
  image_count: number
  formula_count: number
  warnings: string[]
  prepared_at: string
  published_at: string | null
  draft_media_id: string | null
  stale: boolean
}

export type WeChatConfig = {
  configured: boolean
  default_author: string
  title_limit: number
  digest_limit: number
  author_limit: number
}

export type SearchCandidate = {
  title: string
  authors: string[]
  year: number | null
  abstract: string
  url: string
  venue: string
  arxiv_id: string
  citation_count: number | null
  publication_date: string | null
  source: string
  score: number | null
  upvotes?: number | null
  num_comments?: number | null
  display_summary?: string
}

export type RankedCandidate = SearchCandidate & {
  reason: string
  paper_type?: string
  jev_relevance?: number | null
  jev_quality?: number | null
  jev_must_read?: number | null
}

export type SavedCandidate = SearchCandidate & {
  saved_at: string
  display_summary?: string
  reason?: string
  paper_type?: string
}

export type SourceHealth = {
  source: string
  status: 'ok' | 'degraded' | 'unreadable'
  message: string
  item_count: number
  bookmark?: string | null
}

export type RecommendationState = {
  bookmarks: Record<string, string>
  seen_ids: Record<string, string>
  dismissed_ids: Record<string, string>
  liked_ids?: Record<string, string>
  saved_later?: SavedCandidate[]
}

export type RecommendationPreferences = {
  content: string
  research_profile?: string
  focus_keywords: string[]
  exclude_keywords: string[]
  arxiv_categories?: string[]
}

export type RecommendationSnapshot = {
  date: string
  generated_at: string
  corpus_size: number
  candidate_pool_size: number
  candidates: RankedCandidate[]
  trending_candidates?: RankedCandidate[]
  degraded: boolean
  jev_used?: boolean
  jev_evaluated_count?: number
  source_statuses?: SourceHealth[]
  filtered_counts?: Record<string, number>
  preferences_applied?: boolean
}

export type FetchResult = {
  slug: string
  raw_dir: string
  entry_file: string
  has_pdf: boolean
  source_file_count: number
}

export type BatchIngestItem =
  | { arxiv_id: string; slug?: undefined }
  | { slug: string; arxiv_id?: undefined }

export type PublishWeChatPayload = {
  html_path: string
  title?: string
  author?: string
  digest?: string
  cover_path?: string
  thumb_media_id?: string
  save_rendered?: boolean
}

export type MarkdownDocument = {
  document_id: string
  filename: string
  title: string
  created_at: string
  html_path: string
  cover_path: string | null
  html?: string | null
}

type RequestOptions = {
  method?: string
  body?: unknown
}

async function request<T>(
  path: string,
  options: RequestOptions = {}
): Promise<T> {
  const response = await fetch(path, {
    method: options.method ?? 'GET',
    headers: options.body ? { 'Content-Type': 'application/json' } : undefined,
    body: options.body ? JSON.stringify(options.body) : undefined
  })
  if (!response.ok) {
    const payload = await response
      .json()
      .catch(() => ({ detail: response.statusText }))
    throw new Error(payload.detail ?? response.statusText)
  }
  return response.json() as Promise<T>
}

export function listPapers(params: {
  is_read?: boolean
  reviewed?: boolean
  q?: string
} = {}) {
  const search = new URLSearchParams()
  if (params.is_read !== undefined) search.set('is_read', String(params.is_read))
  if (params.reviewed !== undefined)
    search.set('reviewed', String(params.reviewed))
  if (params.q) search.set('q', params.q)
  const suffix = search.toString() ? `?${search.toString()}` : ''
  return request<PaperListItem[]>(`/api/papers${suffix}`)
}

export function getPaper(slug: string) {
  return request<PaperDetail>(`/api/papers/${encodeURIComponent(slug)}`)
}

export type PaperMetaEdits = {
  title: string
  authors: string[]
  abstract: string
  year: number | null
  venue: string
  arxiv_id: string
  url: string
  code_url: string
  tags: string[]
}

/** Save metadata without implicitly marking human verification complete. */
export function updateMeta(
  slug: string,
  expectedUpdatedAt: string,
  edits: PaperMetaEdits | { is_read: boolean }
) {
  return request<PaperDetail>(`/api/papers/${encodeURIComponent(slug)}/meta`, {
    method: 'PATCH',
    body: { expected_updated_at: expectedUpdatedAt, ...edits }
  })
}

/** Marks the "prior works" review switch as done, independent of the meta switch. */
export function markPriorWorksReviewed(
  slug: string,
  expectedUpdatedAt: string
) {
  return request<PaperDetail>(`/api/papers/${encodeURIComponent(slug)}/meta`, {
    method: 'PATCH',
    body: { expected_updated_at: expectedUpdatedAt, prior_works_reviewed: true }
  })
}

export function updateSummary(
  slug: string,
  expectedUpdatedAt: string,
  summary: string
) {
  return request<PaperDetail>(
    `/api/papers/${encodeURIComponent(slug)}/summary`,
    {
      method: 'PATCH',
      body: { expected_updated_at: expectedUpdatedAt, summary }
    }
  )
}

export function updatePriorWorks(
  slug: string,
  expectedUpdatedAt: string,
  priorWorks: PriorWorksPayload
) {
  return request<PaperDetail>(
    `/api/papers/${encodeURIComponent(slug)}/prior-works`,
    {
      method: 'PATCH',
      body: { expected_updated_at: expectedUpdatedAt, ...priorWorks }
    }
  )
}

export function startIngest(
  slug: string,
  only: string[] = ['summary'],
  overwrite = true,
  expectedUpdatedAt?: string,
  mode?: 'workflow' | 'agent'
) {
  return request<JobResponse>(
    `/api/papers/${encodeURIComponent(slug)}/ingest`,
    {
      method: 'POST',
      body: {
        only,
        overwrite,
        expected_updated_at: expectedUpdatedAt,
        ...(mode ? { mode } : {})
      }
    }
  )
}

export function getPaperLint(slug: string) {
  return request<PaperLintReport>(
    `/api/papers/${encodeURIComponent(slug)}/lint`
  )
}

export function getPaperSourceSnippet(
  slug: string,
  path: string,
  startLine = 1,
  endLine?: number
) {
  const search = new URLSearchParams({
    path,
    start_line: String(startLine)
  })
  if (endLine !== undefined) search.set('end_line', String(endLine))
  return request<SourceSnippet>(
    `/api/papers/${encodeURIComponent(slug)}/source?${search.toString()}`
  )
}

export type QAModels = {
  default: string
  models: string[]
  stale: boolean
}

export function getQAModels() {
  return request<QAModels>('/api/papers/qa/models')
}

export function getPaperQAHistory(slug: string) {
  return request<PaperQAHistory>(`/api/papers/${encodeURIComponent(slug)}/qa`)
}

export function clearPaperQAHistory(slug: string, sessionId?: string) {
  const suffix = sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : ''
  return request<PaperQAHistory>(`/api/papers/${encodeURIComponent(slug)}/qa${suffix}`, {
    method: 'DELETE'
  })
}

export function askPaper(
  slug: string,
  payload: {
    question: string
    selected_excerpt?: string | null
    model?: string
    session_id?: string
  }
) {
  return request<JobResponse>(`/api/papers/${encodeURIComponent(slug)}/ask`, {
    method: 'POST',
    body: payload
  })
}

export function getJob(jobId: string) {
  return request<JobResponse>(`/api/jobs/${encodeURIComponent(jobId)}`)
}

export function getJobEvents(jobId: string, afterSeq = 0) {
  const suffix = afterSeq > 0 ? `?after_seq=${afterSeq}` : ''
  return request<JobEvent[]>(
    `/api/jobs/${encodeURIComponent(jobId)}/events${suffix}`
  )
}

export function cancelJob(jobId: string) {
  return request<JobResponse>(
    `/api/jobs/${encodeURIComponent(jobId)}/cancel`,
    { method: 'POST', body: {} }
  )
}

export function listJobs(
  params: {
    slug?: string
    target?: string
    status?: string
    limit?: number
  } = {}
) {
  const search = new URLSearchParams()
  if (params.slug) search.set('slug', params.slug)
  if (params.target) search.set('target', params.target)
  if (params.status) search.set('status', params.status)
  if (params.limit) search.set('limit', String(params.limit))
  const suffix = search.toString() ? `?${search.toString()}` : ''
  return request<JobResponse[]>(`/api/jobs${suffix}`)
}

export function batchReview(slugs: string[], reviewed: boolean) {
  return request<PaperDetail[]>('/api/papers/batch-review', {
    method: 'POST',
    body: { slugs, reviewed }
  })
}

export function batchRead(slugs: string[], is_read: boolean) {
  return request<PaperListItem[]>('/api/papers/batch-read', {
    method: 'POST',
    body: { slugs, is_read }
  })
}

export function batchTags(slugs: string[], add: string[], remove: string[]) {
  return request<PaperListItem[]>('/api/papers/batch-tags', {
    method: 'POST',
    body: { slugs, add, remove }
  })
}

export function publishWeChat(slug: string, payload: PublishWeChatPayload) {
  return request(`/api/papers/${encodeURIComponent(slug)}/publish/wechat`, {
    method: 'POST',
    body: payload
  })
}

export function renderBlogHtml(slug: string, theme?: string) {
  return request<JobResponse>(
    `/api/papers/${encodeURIComponent(slug)}/blog/render-html`,
    {
      method: 'POST',
      body: { theme: theme ?? null }
    }
  )
}

export function getRecommendationsToday(date?: string) {
  const suffix = date ? `?date=${encodeURIComponent(date)}` : ''
  return request<RecommendationSnapshot | null>(
    `/api/recommendations/today${suffix}`
  )
}

export function getTrendingPapers(params: { limit?: number; live?: boolean } = {}) {
  const search = new URLSearchParams()
  if (params.limit) search.set('limit', String(params.limit))
  if (params.live) search.set('live', 'true')
  const suffix = search.toString() ? `?${search.toString()}` : ''
  return request<RankedCandidate[]>(`/api/recommendations/trending${suffix}`)
}

export function getRecommendationState() {
  return request<RecommendationState>('/api/recommendations/state')
}

export function refreshRecommendations(
  params: { max_papers?: number; arxiv_query?: string } = {}
) {
  return request<JobResponse>('/api/recommendations/refresh', {
    method: 'POST',
    body: params
  })
}

export function dismissRecommendation(
  arxivId: string,
  meta?: { title?: string; abstract?: string }
) {
  return request<RecommendationState>('/api/recommendations/dismiss', {
    method: 'POST',
    body: {
      arxiv_id: arxivId,
      title: meta?.title ?? '',
      abstract: meta?.abstract ?? ''
    }
  })
}

export function undismissRecommendation(arxivId: string) {
  return request<RecommendationState>(
    `/api/recommendations/dismiss/${encodeURIComponent(arxivId)}`,
    { method: 'DELETE' }
  )
}

export function likeRecommendation(
  arxivId: string,
  meta?: { title?: string; abstract?: string }
) {
  return request<RecommendationState>('/api/recommendations/like', {
    method: 'POST',
    body: {
      arxiv_id: arxivId,
      title: meta?.title ?? '',
      abstract: meta?.abstract ?? ''
    }
  })
}

export function unlikeRecommendation(arxivId: string) {
  return request<RecommendationState>(
    `/api/recommendations/like/${encodeURIComponent(arxivId)}`,
    { method: 'DELETE' }
  )
}

export function savePaperForLater(candidate: SearchCandidate | RankedCandidate) {
  return request<RecommendationState>('/api/recommendations/saved', {
    method: 'POST',
    body: {
      arxiv_id: candidate.arxiv_id,
      title: candidate.title,
      authors: candidate.authors,
      year: candidate.year,
      abstract: candidate.abstract,
      url: candidate.url,
      venue: candidate.venue,
      source: candidate.source,
      upvotes: candidate.upvotes ?? null,
      num_comments: candidate.num_comments ?? null,
      display_summary: candidate.display_summary ?? '',
      reason: 'reason' in candidate ? candidate.reason : '',
      paper_type: 'paper_type' in candidate ? (candidate.paper_type ?? '') : ''
    }
  })
}

export function removeSavedPaper(arxivId: string) {
  return request<RecommendationState>(
    `/api/recommendations/saved/${encodeURIComponent(arxivId)}`,
    { method: 'DELETE' }
  )
}

export function getRecommendationPreferences() {
  return request<RecommendationPreferences>('/api/recommendations/preferences')
}

export function updateRecommendationPreferences(content: string) {
  return request<RecommendationPreferences>('/api/recommendations/preferences', {
    method: 'PUT',
    body: { content }
  })
}

export function lookupArxivPaper(arxivId: string) {
  return request<SearchCandidate>(
    `/api/search/arxiv/${encodeURIComponent(arxivId)}`
  )
}

export function searchPapers(params: {
  q: string
  start_year?: number
  end_year?: number
  max_results?: number
}) {
  const search = new URLSearchParams()
  search.set('q', params.q)
  if (params.start_year) search.set('start_year', String(params.start_year))
  if (params.end_year) search.set('end_year', String(params.end_year))
  if (params.max_results) search.set('max_results', String(params.max_results))
  return request<SearchCandidate[]>(`/api/search?${search.toString()}`)
}

export function fetchPaper(
  arxivId: string,
  options: {
    andIngest?: boolean
    overwrite?: boolean
    mode?: 'workflow' | 'agent'
  } = {}
) {
  return request<JobResponse>('/api/papers/fetch', {
    method: 'POST',
    body: {
      arxiv_id: arxivId,
      and_ingest: options.andIngest ?? false,
      overwrite: options.overwrite ?? false,
      ...(options.mode ? { mode: options.mode } : {})
    }
  })
}

export function batchIngest(items: BatchIngestItem[], overwrite = false) {
  return request<JobResponse[]>('/api/papers/batch-ingest', {
    method: 'POST',
    body: { items, overwrite }
  })
}

export async function renderMarkdownDocument(input: {
  file: File
  images?: File[]
  cover?: File | null
  theme?: string
}) {
  const form = new FormData()
  form.append('file', input.file)
  for (const image of input.images ?? []) form.append('images', image)
  if (input.cover) form.append('cover', input.cover)
  form.append('theme', input.theme ?? '摸鱼绿')
  const response = await fetch('/api/publishing/markdown/render', {
    method: 'POST',
    body: form
  })
  if (!response.ok) {
    const payload = await response
      .json()
      .catch(() => ({ detail: response.statusText }))
    throw new Error(payload.detail ?? response.statusText)
  }
  return response.json() as Promise<MarkdownDocument>
}

export function listMarkdownDocuments() {
  return request<MarkdownDocument[]>('/api/publishing/markdown')
}

export function getMarkdownDocument(documentId: string) {
  return request<MarkdownDocument>(
    `/api/publishing/markdown/${encodeURIComponent(documentId)}`
  )
}

export function publishMarkdownDocument(
  documentId: string,
  payload: {
    title?: string
    author?: string
    digest?: string
    thumb_media_id?: string
  }
) {
  return request<JobResponse>(
    `/api/publishing/markdown/${encodeURIComponent(documentId)}/publish`,
    {
      method: 'POST',
      body: payload
    }
  )
}

export function getWeChatConfig() {
  return request<WeChatConfig>('/api/publishing/wechat/config')
}

export function getWeChatPackage(slug: string) {
  return request<WeChatPackage | null>(
    `/api/papers/${encodeURIComponent(slug)}/wechat`
  )
}

export function prepareWeChatPackage(
  slug: string,
  payload: {
    title?: string
    digest?: string
    author?: string
    regenerate_headline?: boolean
    publish?: boolean
  }
) {
  return request<JobResponse>(
    `/api/papers/${encodeURIComponent(slug)}/wechat/prepare`,
    { method: 'POST', body: payload }
  )
}

export function publishWeChatPackage(slug: string) {
  return request<JobResponse>(
    `/api/papers/${encodeURIComponent(slug)}/wechat/publish`,
    { method: 'POST', body: {} }
  )
}

export function updateWeChatPackage(
  slug: string,
  payload: { title?: string; digest?: string; author?: string }
) {
  return request<WeChatPackage>(
    `/api/papers/${encodeURIComponent(slug)}/wechat`,
    { method: 'PATCH', body: payload }
  )
}

export async function uploadWeChatCover(slug: string, file: File) {
  const form = new FormData()
  form.append('file', file)
  const response = await fetch(
    `/api/papers/${encodeURIComponent(slug)}/wechat/cover`,
    { method: 'POST', body: form }
  )
  if (!response.ok) {
    const payload = await response
      .json()
      .catch(() => ({ detail: response.statusText }))
    throw new Error(payload.detail ?? response.statusText)
  }
  return response.json() as Promise<WeChatPackage>
}

export function resetWeChatCover(slug: string) {
  return request<WeChatPackage>(
    `/api/papers/${encodeURIComponent(slug)}/wechat/cover`,
    { method: 'DELETE' }
  )
}

export type LineagePaperRef = {
  slug: string
  title: string
  year?: number | null
  role: string
  relationship_sentence: string
}

export type UpstreamPriorWork = {
  key: string
  title: string
  authors: string
  year?: number | null
  arxiv_id?: string | null
  role: string
  relationship_sentence: string
  in_library: boolean
  library_slug?: string | null
  also_cited_by: LineagePaperRef[]
}

export type SharedPriorWorkBrief = {
  key: string
  title: string
  arxiv_id?: string | null
  in_library: boolean
  library_slug?: string | null
}

export type RelatedLibraryPaper = {
  slug: string
  title: string
  year?: number | null
  primary_pattern: string
  shared_count: number
  shared_prior_works: SharedPriorWorkBrief[]
}

export type PaperLineage = {
  slug: string
  title: string
  upstream: UpstreamPriorWork[]
  downstream: LineagePaperRef[]
  related: RelatedLibraryPaper[]
}

export type FoundationPaperItem = {
  key: string
  title: string
  authors: string
  year?: number | null
  arxiv_id?: string | null
  in_library: boolean
  library_slug?: string | null
  cited_count: number
  authority_score?: number
  roles: Record<string, number>
  citing_papers: LineagePaperRef[]
}

export type FoundationsResponse = {
  total_papers: number
  total_relations: number
  total_foundations: number
  foundations: FoundationPaperItem[]
}

export type ClusterPaperItem = {
  slug: string
  title: string
  year?: number | null
  primary_pattern: string
  connection_count: number
}

export type ClusterFoundationBrief = {
  key: string
  title: string
  arxiv_id?: string | null
  in_library: boolean
  library_slug?: string | null
  cited_count: number
}

export type ResearchCluster = {
  cluster_id: number
  label: string
  paper_count: number
  top_foundations: ClusterFoundationBrief[]
  papers: ClusterPaperItem[]
}

export type ClustersResponse = {
  total_papers: number
  clustered_papers: number
  unclustered_count: number
  clusters: ResearchCluster[]
}

export type EgoGraphNode = {
  id: string
  label: string
  title: string
  kind: 'center' | 'upstream' | 'downstream' | 'peer'
  year?: number | null
  arxiv_id?: string | null
  slug?: string | null
  in_library: boolean
  role: string
  cited_count: number
}

export type EgoGraphEdge = {
  source: string
  target: string
  kind: 'cites' | 'co_cited'
  role: string
  label: string
}

export type PaperEgoGraph = {
  slug: string
  title: string
  nodes: EgoGraphNode[]
  edges: EgoGraphEdge[]
}

export type ClusterGraphNode = {
  id: string
  label: string
  title: string
  year?: number | null
  arxiv_id?: string | null
  slug?: string | null
  in_library: boolean
  primary_pattern: string
  cited_count: number
  authority_score: number
}

export type ClusterGraphEdge = {
  source: string
  target: string
  role: string
  relationship_sentence: string
}

export type ClusterGraph = {
  cluster_id: number
  label: string
  paper_count: number
  nodes: ClusterGraphNode[]
  edges: ClusterGraphEdge[]
}

export function getPaperLineage(slug: string, maxRelated = 8) {
  return request<PaperLineage>(
    `/api/papers/${encodeURIComponent(slug)}/lineage?max_related=${maxRelated}`
  )
}

export function getPaperEgoGraph(slug: string, maxPeers = 4) {
  return request<PaperEgoGraph>(
    `/api/papers/${encodeURIComponent(slug)}/ego-graph?max_peers=${maxPeers}`
  )
}

export function getClusterGraph(clusterId: number, maxExternalFoundations = 8) {
  return request<ClusterGraph>(
    `/api/lineage/clusters/${clusterId}/graph?max_external_foundations=${maxExternalFoundations}`
  )
}

export function getLineageFoundations(params?: {
  limit?: number
  only_unread?: boolean
  min_citations?: number
}) {
  const search = new URLSearchParams()
  if (params?.limit !== undefined) search.set('limit', String(params.limit))
  if (params?.only_unread !== undefined)
    search.set('only_unread', String(params.only_unread))
  if (params?.min_citations !== undefined)
    search.set('min_citations', String(params.min_citations))
  const suffix = search.toString() ? `?${search.toString()}` : ''
  return request<FoundationsResponse>(`/api/lineage/foundations${suffix}`)
}

export function getLineageClusters(minClusterSize = 2) {
  return request<ClustersResponse>(
    `/api/lineage/clusters?min_cluster_size=${minClusterSize}`
  )
}

/** Human verification is an explicit action, separate from saving content. */
export function markMetaReviewed(slug: string, expectedUpdatedAt: string) {
  return request<PaperDetail>(`/api/papers/${encodeURIComponent(slug)}/meta`, {
    method: 'PATCH',
    body: { expected_updated_at: expectedUpdatedAt, meta_reviewed: true }
  })
}

/** Sequential polling avoids overlapping requests and stale terminal responses. */
export async function pollJob(
  jobId: string,
  onUpdate?: (job: JobResponse) => void,
  intervalMs = 900
): Promise<JobResponse> {
  let failures = 0
  for (;;) {
    try {
      const job = await getJob(jobId)
      failures = 0
      onUpdate?.(job)
      if (
        job.status === 'succeeded' ||
        job.status === 'failed' ||
        job.status === 'cancelled'
      )
        return job
    } catch (err) {
      failures += 1
      if (failures >= 5) throw err
    }
    await new Promise((resolve) => window.setTimeout(resolve, intervalMs))
  }
}

export type RadarWeekSummary = {
  week_id: string
  date_range_zh?: string
  start_date: string
  end_date: string
  categories: string[]
  total_papers: number
  industry_hit_count: number
  academic_hit_count: number
  hf_hit_count: number
  has_analysis: boolean
  has_report: boolean
  updated_at: string
}

export type RadarWeeksResponse = {
  default_week: string
  default_categories: string
  weeks: RadarWeekSummary[]
}

export type RadarPaperSummary = {
  arxiv_id: string
  title: string
  title_zh?: string
  summary_zh?: string
  brief_tag?: string
  url: string
  authors: string[]
  primary_category: string
  categories: string[]
  track: string
  track_zh?: string
  paper_type: string
  hf_upvotes: number
  hf_comments: number
  hf_organization: string
  github_stars?: number | null
  code_urls: string[]
  model_urls: string[]
  accepted_venue?: string | null
  matched_industry_labs: string[]
  matched_academic_groups: string[]
  matched_pis: string[]
  jev_quality?: number | null
  jev_must_read?: number | null
  composite_score: number
  in_library: boolean
  abstract: string
}

export type RadarLabGroup = {
  entity_id: string
  entity_name: string
  display_name?: string
  entity_kind: 'industry' | 'academic'
  region: 'global' | 'china'
  subtitle: string
  total_papers: number
  featured_ids: string[]
  overflow_ids: string[]
}

export type RadarHfItem = {
  rank: number
  arxiv_id: string
  upvotes: number
  num_comments: number
  covered_in_part2: boolean
  part2_entity: string
}

export type RadarTrackStat = {
  track: string
  count: number
  share_pct: number
  prev_week_count?: number | null
  wow_delta_pct?: number | null
}

export type RadarBurstTerm = {
  term: string
  current_count: number
  baseline_avg: number
  burst_score: number
}

export type RadarWeekDetail = {
  week_id: string
  date_range_zh?: string
  start_date: string
  end_date: string
  categories: string[]
  total_papers: number
  analysis: {
    week_id: string
    jev_evaluated_count: number
    html_verified_count: number
    stats: {
      total_papers: number
      new_v1_count: number
      updated_v2_count: number
      prev_week_id?: string | null
      prev_week_total?: number | null
      wow_delta_pct?: number | null
      code_paper_count: number
      code_rate_pct: number
      model_paper_count: number
      hf_hit_count: number
      industry_lab_hit_count: number
      academic_group_hit_count: number
      track_stats: RadarTrackStat[]
      burst_terms: RadarBurstTerm[]
    }
    industry_groups: RadarLabGroup[]
    academic_groups: RadarLabGroup[]
    hf_highlights: RadarHfItem[]
  } | null
  charts: Record<string, string>
  papers_by_id: Record<string, RadarPaperSummary>
  hf_top_ids?: string[]
  report_markdown: string
  has_html: boolean
  wechat_package: {
    title?: string
    author?: string
    digest?: string
    renderer?: string
    theme?: string
    last_media_id?: string
    uploaded_image_count?: number
    prepared_at?: string
    published_at?: string
  } | null
}

export type RadarWatchlistPayload = {
  path: string
  yaml_content: string
  industry_lab_count: number
  academic_group_count: number
  track_count: number
}

export function listRadarWeeks() {
  return request<RadarWeeksResponse>('/api/radar/weeks')
}

export function getRadarWeekDetail(weekId: string) {
  return request<RadarWeekDetail>(
    `/api/radar/weeks/${encodeURIComponent(weekId)}`
  )
}

export function runRadarJob(payload: {
  week_id?: string
  categories?: string
  mode?: 'agent' | 'workflow'
  backfill_weeks?: number
  harvest?: boolean
  use_jev?: boolean
  use_html_verify?: boolean
  use_llm?: boolean
}) {
  return request<JobResponse>('/api/radar/run', {
    method: 'POST',
    body: payload
  })
}

export function getRadarWatchlist() {
  return request<RadarWatchlistPayload>('/api/radar/watchlist')
}

export function saveRadarWatchlist(yamlContent: string) {
  return request<RadarWatchlistPayload>('/api/radar/watchlist', {
    method: 'PUT',
    body: { yaml_content: yamlContent }
  })
}

export function saveRadarReport(weekId: string, markdown: string) {
  return request<{
    week_id: string
    report_path: string
    lint: { ok: boolean; errors: string[]; warnings: string[]; char_count: number }
  }>(`/api/radar/weeks/${encodeURIComponent(weekId)}/report`, {
    method: 'PUT',
    body: { markdown }
  })
}

export function prepareRadarWeChat(
  weekId: string,
  payload: {
    renderer?: 'cursor' | 'local'
    theme?: string
    title?: string
    author?: string
    digest?: string
  }
) {
  return request<JobResponse>(
    `/api/radar/weeks/${encodeURIComponent(weekId)}/prepare-wechat`,
    { method: 'POST', body: payload }
  )
}

export function publishRadarWeChat(
  weekId: string,
  payload: {
    renderer?: 'cursor' | 'local'
    theme?: string
    title?: string
    author?: string
    digest?: string
    reuse_existing_html?: boolean
  }
) {
  return request<JobResponse>(
    `/api/radar/weeks/${encodeURIComponent(weekId)}/publish-wechat`,
    { method: 'POST', body: payload }
  )
}
