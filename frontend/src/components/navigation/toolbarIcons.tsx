import type { ComponentType } from 'react'
import {
  ApartmentOutlined,
  DatabaseOutlined,
  FolderOutlined,
  GlobalOutlined,
  LineChartOutlined,
} from '@ant-design/icons'

import type { ToolbarGroupId } from '../../features/registry'

export const TOOLBAR_GROUP_ICONS: Record<
  ToolbarGroupId,
  ComponentType<{ className?: string }>
> = {
  file: FolderOutlined,
  data: DatabaseOutlined,
  timeseries: LineChartOutlined,
  spatial: GlobalOutlined,
  compare: ApartmentOutlined,
}
