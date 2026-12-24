import type { ReactNode } from 'react'
import type { LucideIcon } from 'lucide-react'

type Props = {
  icon: LucideIcon
  title: string
  description: ReactNode
  children?: ReactNode
}

export default function PageHeading({
  icon: Icon,
  title,
  description,
  children
}: Props) {
  return (
    <header className="page-heading">
      <div className="heading-copy">
        <span className="heading-icon">
          <Icon size={22} />
        </span>
        <div>
          <h1>{title}</h1>
          <p>{description}</p>
        </div>
      </div>
      {children}
    </header>
  )
}
