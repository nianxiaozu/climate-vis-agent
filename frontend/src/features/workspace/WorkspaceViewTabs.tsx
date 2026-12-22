import { Tabs } from 'antd'

import { EmptyState } from '../../components/common/EmptyState'
import { DatasetDataView } from './DatasetDataView'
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
          children: (
            <div className={styles.reservedView}>
              <EmptyState
                status="planned"
                title="地图视图预留"
                description="后续将在这里支持地图点选、区域选择、气候态与异常场等空间功能。"
              />
            </div>
          ),
        },
        {
          key: 'chart',
          label: '图表视图',
          children: (
            <div className={styles.reservedView}>
              <EmptyState
                status="planned"
                title="图表视图预留"
                description="后续使用 ECharts 渲染时序、谱分析等真实结果。当前没有可绘制的数据，不展示示例图或模拟结果。"
              />
            </div>
          ),
        },
        {
          key: 'analysis',
          label: '分析视图',
          children: (
            <div className={styles.reservedView}>
              <EmptyState
                status="planned"
                title="分析视图预留"
                description="后续将在这里放置参数面板、分析结果、方法说明与来源记录。"
              />
            </div>
          ),
        },
      ]}
    />
  )
}
