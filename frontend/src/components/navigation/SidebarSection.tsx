import type { ReactNode } from 'react'

import type { FeatureStatus } from '../../features/registry'
import { FeatureStatusTag } from '../common/FeatureStatusTag'
import styles from './navigation.module.css'

interface SidebarSectionProps {
  title: string
  status?: FeatureStatus
  children: ReactNode
}

export function SidebarSection({
  title,
  status,
  children,
}: SidebarSectionProps) {
  return (
    <section className={styles.sidebarSection}>
      <div className={styles.sidebarSectionHeader}>
        <h2>{title}</h2>
        {status ? <FeatureStatusTag status={status} /> : null}
      </div>
      <div className={styles.sidebarSectionBody}>{children}</div>
    </section>
  )
}
