import { Check, Circle } from 'lucide-react'

type Props = {
  title: string
  read: boolean
  disabled: boolean
  onClick: () => void
}

export default function ReadButton({ title, read, disabled, onClick }: Props) {
  const action = read ? '标为未读' : '标为已读'
  return (
    <button
      type="button"
      className={`inline-flex shrink-0 items-center gap-1 rounded-full border px-2 py-1 text-xs font-medium disabled:opacity-50 hover:border-moss ${
        read
          ? 'border-line text-body'
          : 'border-transparent bg-moss-soft text-moss'
      }`}
      aria-label={`${action}：${title}`}
      title={action}
      disabled={disabled}
      onClick={onClick}
    >
      {read ? <Check size={13} /> : <Circle size={7} fill="currentColor" />}
      {read ? '已读' : '未读'}
    </button>
  )
}
