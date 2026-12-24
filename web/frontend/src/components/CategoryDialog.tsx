import { useState } from 'react'
import { Plus } from 'lucide-react'
import { batchTags, PaperListItem } from '../api/client'
import Dialog from './Dialog'

type Props = {
  papers: PaperListItem[]
  categories: string[]
  onClose: () => void
  onSaved: (papers: PaperListItem[]) => void
}

export default function CategoryDialog({
  papers,
  categories,
  onClose,
  onSaved
}: Props) {
  const [draft, setDraft] = useState('')
  const [changes, setChanges] = useState(new Map<string, boolean>())
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const names = Array.from(new Set([...categories, ...changes.keys()]))
  const count = (name: string) =>
    papers.filter((p) => p.tags?.includes(name)).length

  function change(name: string, checked: boolean) {
    const next = new Map(changes)
    if (count(name) === (checked ? papers.length : 0)) next.delete(name)
    else next.set(name, checked)
    setChanges(next)
  }

  function create() {
    if (!draft.trim()) return
    change(draft.trim(), true)
    setDraft('')
  }

  async function save() {
    const pending = new Map(changes)
    if (draft.trim()) pending.set(draft.trim(), true)
    const add: string[] = []
    const remove: string[] = []
    pending.forEach((checked, name) => (checked ? add : remove).push(name))
    setSaving(true)
    setError('')
    try {
      const updated = await batchTags(
        papers.map((p) => p.slug),
        add,
        remove
      )
      onSaved(updated)
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存失败，请重试')
      setSaving(false)
    }
  }

  return (
    <Dialog
      title={`编辑分类 · ${papers.length} 篇`}
      onClose={onClose}
      closeDisabled={saving}
    >
      <fieldset className="min-w-0 space-y-4 p-5" disabled={saving}>
        <p className="line-clamp-2 text-sm text-body">
          {papers.length === 1
            ? papers[0].title
            : '只修改你勾选或取消的分类，其他分类保持不变。'}
        </p>
        <form
          className="flex gap-2"
          onSubmit={(event) => {
            event.preventDefault()
            create()
          }}
        >
          <input
            aria-label="新分类名称"
            className="field-input min-w-0 flex-1"
            placeholder="新分类，如「知识图谱」"
            maxLength={40}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
          />
          <button
            type="submit"
            className="action-button h-10"
            disabled={!draft.trim()}
          >
            <Plus size={14} />
            新建并选中
          </button>
        </form>
        <div className="max-h-[35vh] overflow-y-auto">
          {!names.length && (
            <p className="py-2 text-xs text-muted">
              一篇论文可加入多个分类。输入名称后保存即可。
            </p>
          )}
          {names.map((name) => {
            const n = count(name)
            const partial = n > 0 && n < papers.length && !changes.has(name)
            return (
              <label
                className="flex cursor-pointer items-center gap-3 rounded-lg p-2 text-sm hover:bg-fog"
                key={name}
              >
                <input
                  type="checkbox"
                  className="h-4 w-4 shrink-0 accent-moss"
                  aria-label={name}
                  ref={(node) => {
                    if (node) node.indeterminate = partial
                  }}
                  checked={changes.get(name) ?? n === papers.length}
                  onChange={(event) => change(name, event.target.checked)}
                />
                <span className="min-w-0 flex-1 break-words">{name}</span>
                <span className="text-xs text-muted">
                  {partial
                    ? `${n}/${papers.length} 篇已加入`
                    : changes.has(name)
                      ? changes.get(name)
                        ? '将加入'
                        : '将移除'
                      : ''}
                </span>
              </label>
            )
          })}
        </div>
        {error && (
          <p role="alert" className="alert-error">
            {error}
          </p>
        )}
        <div className="flex justify-end gap-2">
          <button className="action-button" onClick={onClose}>
            取消
          </button>
          <button
            className="button-primary h-9"
            onClick={() => void save()}
            disabled={!changes.size && !draft.trim()}
          >
            {saving ? '保存中…' : '保存分类'}
          </button>
        </div>
      </fieldset>
    </Dialog>
  )
}
