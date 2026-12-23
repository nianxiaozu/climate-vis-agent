import { Tabs } from 'antd'

import { DatasetDataView } from './DatasetDataView'
import { WorkspaceAnalysisView } from './WorkspaceAnalysisView'
import { WorkspaceChartView } from './WorkspaceChartView'
import { WorkspaceMapView } from './WorkspaceMapView'
import styles from './workspace.module.css'

interface WorkspaceViewTabsProps {
  value: string
  onChange: (value: string) => void
}

export function WorkspaceViewTabs({
  value,
  onChange,
}: WorkspaceViewTabsProps) {
  return (
    <Tabs
      className={styles.workspaceTabs}
      activeKey={value}
      onChange={onChange}
      items={[
        {
          key: 'data',
          label: '数据视图',
          children: <DatasetDataView />,
        },
        {
          key: 'map',
          label: '地图视图',
          children: <WorkspaceMapView active={value === 'map'} />,
        },
        {
          key: 'chart',
          label: '图表视图',
          children: <WorkspaceChartView active={value === 'chart'} />,
        },
        {
          key: 'analysis',
          label: '分析视图',
          children: <WorkspaceAnalysisView active={value === 'analysis'} />,
        },
      ]}
    />
  )
}
