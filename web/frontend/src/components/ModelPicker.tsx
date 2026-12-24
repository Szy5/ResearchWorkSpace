import { useEffect, useState } from 'react'
import {
  autoUpdate,
  flip,
  FloatingFocusManager,
  FloatingPortal,
  offset,
  shift,
  size,
  useClick,
  useDismiss,
  useFloating,
  useInteractions,
  useRole
} from '@floating-ui/react'
import { Command } from 'cmdk'
import { Check, ChevronDown, Cpu, Search } from 'lucide-react'
import { getQAModels, type QAModels } from '../api/client'

const families = ['Claude', 'Gemini', 'GPT']

type Props = {
  value: string
  onChange: (model: string) => void
  disabled: boolean
}

export default function ModelPicker({ value, onChange, disabled }: Props) {
  const [open, setOpen] = useState(false)
  const [catalog, setCatalog] = useState<QAModels>()
  const [failed, setFailed] = useState(false)
  const { refs, floatingStyles, context } = useFloating({
    open,
    onOpenChange: setOpen,
    placement: 'top-start',
    whileElementsMounted: autoUpdate,
    middleware: [
      offset(6),
      flip({ padding: 10 }),
      shift({ padding: 10 }),
      size({
        padding: 10,
        apply({ elements, availableHeight }) {
          elements.floating.style.maxHeight = `${Math.max(0, availableHeight)}px`
        }
      })
    ]
  })
  const { getReferenceProps, getFloatingProps } = useInteractions([
    useClick(context),
    useDismiss(context),
    useRole(context)
  ])

  useEffect(() => {
    if (disabled) setOpen(false)
  }, [disabled])

  // Opening the menu refreshes the server's cached list, even in a long session.
  useEffect(() => {
    if (!open && catalog) return
    let cancelled = false
    void getQAModels().then(
      (result) => {
        if (cancelled) return
        setCatalog(result)
        setFailed(result.stale)
      },
      () => {
        if (!cancelled) setFailed(true)
      }
    )
    return () => {
      cancelled = true
    }
  }, [open])

  const current = value || catalog?.default
  const models = catalog?.models.filter((id) => id !== catalog.default) ?? []
  function option(id: string, isDefault = false) {
    const selected = isDefault ? !value || value === id : value === id
    return (
      <Command.Item
        key={id}
        value={id}
        keywords={isDefault ? ['默认'] : []}
        onSelect={() => {
          onChange(isDefault ? '' : id)
          setOpen(false)
        }}
      >
        <span className="truncate">{id}</span>
        {isDefault && (
          <span className="shrink-0 text-[11px] text-muted">默认</span>
        )}
        {selected && <Check size={14} className="ml-auto shrink-0 text-moss" />}
      </Command.Item>
    )
  }

  return (
    <>
      <button
        ref={refs.setReference}
        type="button"
        className="flex max-w-full items-center gap-1.5 self-start rounded-lg px-2 py-1 text-xs text-body hover:bg-fog disabled:opacity-60"
        aria-label={`选择伴读模型，当前为${current || '默认模型'}`}
        disabled={disabled}
        {...getReferenceProps()}
      >
        <Cpu size={13} className="shrink-0 text-moss" />
        <span className="truncate">{current || '默认模型'}</span>
        {value && catalog && !catalog.models.includes(value) && !failed && (
          <span className="shrink-0 text-copper">暂不可用</span>
        )}
        <ChevronDown size={12} className="shrink-0" />
      </button>
      {open && (
        <FloatingPortal>
          <FloatingFocusManager context={context} modal={false}>
            <div
              ref={refs.setFloating}
              style={floatingStyles}
              className="model-picker"
              aria-label="选择伴读模型"
              {...getFloatingProps()}
            >
              <Command
                label="搜索伴读模型"
                defaultValue={
                  catalog?.models.includes(value) ? value : undefined
                }
                loop
              >
                <div className="flex shrink-0 items-center gap-2 border-b border-line px-3 focus-within:border-moss">
                  <Search size={14} className="text-muted" />
                  <Command.Input
                    placeholder="搜索 Claude、Gemini、GPT…"
                    className="h-10 min-w-0 flex-1 bg-transparent outline-none"
                  />
                </div>
                {failed && (
                  <p className="px-3 pt-2 text-xs text-copper" role="status">
                    模型列表暂时无法刷新，仍可选择默认模型。
                  </p>
                )}
                <Command.List>
                  {!catalog && !failed ? (
                    <Command.Loading>正在获取模型…</Command.Loading>
                  ) : (
                    <Command.Empty>没有匹配的模型</Command.Empty>
                  )}
                  {option(catalog?.default || '默认模型', true)}
                  {families.map((family) => {
                    const group = models.filter((id) =>
                      id.startsWith(family.toLowerCase() + '-')
                    )
                    return group.length ? (
                      <Command.Group key={family} heading={family}>
                        {group.map((id) => option(id))}
                      </Command.Group>
                    ) : null
                  })}
                </Command.List>
              </Command>
            </div>
          </FloatingFocusManager>
        </FloatingPortal>
      )}
    </>
  )
}
