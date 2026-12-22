import type { ComponentType } from 'react'
import {
  ApartmentOutlined,
  DatabaseOutlined,
  ExperimentOutlined,
  ExportOutlined,
  FolderOutlined,
  GlobalOutlined,
  LineChartOutlined,
  RobotOutlined,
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
  advanced: ExperimentOutlined,
  compare: ApartmentOutlined,
  export: ExportOutlined,
  agent: RobotOutlined,
}
