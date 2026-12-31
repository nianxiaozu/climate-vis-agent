export type FeatureStatus = 'active' | 'planned' | 'in_progress' | 'disabled'

export type ToolbarGroupId =
  | 'file'
  | 'data'
  | 'timeseries'
  | 'spatial'
  | 'advanced'
  | 'compare'
  | 'agent'

export type FeatureAction =
  | 'file.upload'
  | 'file.download'
  | 'file.delete'
  | 'data.list'

export type TimeSeriesView = 'summary' | 'power-spectrum' | 'wavelet' | 'period' | 'emd'
export const SPATIAL_VIEW_TITLES = {
  eof: 'EOF 分解',
  'spatial-trend': '空间趋势与 MK 检验',
  'spatial-regression': '空间回归',
  'spatial-correlation': '空间相关与滞后相关',
  'pattern-correlation': '型态相关',
  'spatial-moments': '空间偏度与峰度',
} as const
export type SpatialAnalysisView = keyof typeof SPATIAL_VIEW_TITLES
export type WorkspaceView = 'data' | 'map' | 'chart' | 'preprocess' | TimeSeriesView | SpatialAnalysisView
export type FeatureRoute = '/chat' | `/workspace?view=${WorkspaceView}`

export interface FeatureDefinition {
  id: string
  group: ToolbarGroupId
  label: string
  description: string
  status: FeatureStatus
  action?: FeatureAction
  route?: FeatureRoute
  disabledReason?: string
}

export interface FeatureAvailability {
  available: boolean
  reason?: string
}

export type FeatureAvailabilityMap = Partial<
  Record<string, FeatureAvailability>
>

export interface ToolbarGroupDefinition {
  id: ToolbarGroupId
  label: string
  featureIds: readonly string[]
}

const SPATIAL_TOOLBAR_LABEL_OVERRIDES: Partial<Record<SpatialAnalysisView, string>> = {
  'spatial-trend': '趋势检验',
  'spatial-correlation': '空间相关',
  'spatial-moments': '偏度与峰度',
}

const SPATIAL_FEATURES: FeatureDefinition[] = Object.entries(SPATIAL_VIEW_TITLES).map(([view, title]) => {
  const spatialView = view as SpatialAnalysisView
  const label = SPATIAL_TOOLBAR_LABEL_OVERRIDES[spatialView] ?? title
  return {
    id: `spatial.${spatialView.replace(/^spatial-/, '')}`,
    group: 'spatial',
    label,
    description: label,
    status: 'active',
    route: `/workspace?view=${spatialView}`,
  }
})

const FEATURES: FeatureDefinition[] = [
  {
    id: 'file.upload',
    group: 'file',
    label: '上传数据集',
    description: '选择 NetCDF 文件并上传到当前后端。',
    status: 'active',
    action: 'file.upload',
  },
  {
    id: 'file.download',
    group: 'file',
    label: '下载原文件',
    description: '下载当前数据集的原始 NetCDF 文件。',
    status: 'active',
    action: 'file.download',
  },
  {
    id: 'file.delete',
    group: 'file',
    label: '删除数据集',
    description: '删除当前选中数据集的原始文件和 DataNode 缓存。',
    status: 'active',
    action: 'file.delete',
  },
  {
    id: 'data.structure',
    group: 'data',
    label: '查看数据集结构',
    description: '查看当前数据集的维度、坐标、变量与属性。',
    status: 'active',
    route: '/workspace?view=data',
  },
  {
    id: 'data.list',
    group: 'data',
    label: '数据集目录',
    description: '搜索和打开已上传的数据集。',
    status: 'active',
    action: 'data.list',
  },
  {
    id: 'data.series',
    group: 'data',
    label: '查看序列',
    description: '查看变量序列，自动对其余维度求平均。',
    status: 'active',
    route: '/workspace?view=chart',
  },
  {
    id: 'data.field',
    group: 'data',
    label: '查看空间场',
    description: '查看二维空间场，或按维度计算平均后的经纬度场。',
    status: 'active',
    route: '/workspace?view=map',
  },
  {
    id: 'data.preprocess',
    group: 'data',
    label: '预处理',
    description: '去趋势、滤波和标准化。',
    status: 'active',
    route: '/workspace?view=preprocess',
  },
  {
    id: 'timeseries.summary',
    group: 'timeseries',
    label: '描述统计',
    description: '查看样本数量、均值、分位数与直方图。',
    status: 'active',
    route: '/workspace?view=summary',
  },
  {
    id: 'timeseries.powerSpectrum',
    group: 'timeseries',
    label: '功率谱',
    description: '计算周期图或 REDFIT 功率谱。',
    status: 'active',
    route: '/workspace?view=power-spectrum',
  },
  {
    id: 'timeseries.wavelet',
    group: 'timeseries',
    label: '小波分析',
    description: '连续小波谱、显著性与影响锥。',
    status: 'active',
    route: '/workspace?view=wavelet',
  },
  {
    id: 'timeseries.period',
    group: 'timeseries',
    label: '周期识别',
    description: '从谱峰或自相关峰识别周期。',
    status: 'active',
    route: '/workspace?view=period',
  },
  {
    id: 'timeseries.emd',
    group: 'timeseries',
    label: 'EMD 分解',
    description: '经验模态分解及集合经验模态分解。',
    status: 'active',
    route: '/workspace?view=emd',
  },
  ...SPATIAL_FEATURES,
  {
    id: 'advanced.abruptChange',
    group: 'advanced',
    label: '突变检测',
    description: 'Mann-Kendall、滑动 t、Pettitt 等方法。',
    status: 'planned',
  },
  {
    id: 'advanced.crossSpectrum',
    group: 'advanced',
    label: '交叉谱',
    description: '相干谱、相位谱和交叉谱分析。',
    status: 'planned',
  },
  {
    id: 'compare.multiSeries',
    group: 'compare',
    label: '多序列对比',
    description: '对标准化序列或多个分析结果进行对比。',
    status: 'planned',
  },
  {
    id: 'compare.crossFile',
    group: 'compare',
    label: '跨文件相关',
    description: '按时间对齐后计算相关与滞后相关。',
    status: 'planned',
  },
  {
    id: 'agent.open',
    group: 'agent',
    label: 'Climate Agent',
    description: '打开独立的 Climate Agent 对话页面。',
    status: 'active',
    route: '/chat',
  },
]

export const FEATURE_REGISTRY: readonly FeatureDefinition[] = FEATURES

export const FEATURE_BY_ID: ReadonlyMap<string, FeatureDefinition> = new Map(
  FEATURES.map((feature) => [feature.id, feature]),
)

export const TOOLBAR_GROUPS: readonly ToolbarGroupDefinition[] = [
  {
    id: 'file',
    label: '文件',
    featureIds: ['file.upload', 'file.download', 'file.delete'],
  },
  {
    id: 'data',
    label: '数据',
    featureIds: [
      'data.structure',
      'data.list',
      'data.field',
      'data.series',
      'data.preprocess',
    ],
  },
  {
    id: 'timeseries',
    label: '时序分析',
    featureIds: [
      'timeseries.summary',
      'timeseries.powerSpectrum',
      'timeseries.wavelet',
      'timeseries.period',
      'timeseries.emd',
    ],
  },
  {
    id: 'spatial',
    label: '空间分析',
    featureIds: SPATIAL_FEATURES.map(({ id }) => id),
  },
  {
    id: 'advanced',
    label: '高级分析',
    featureIds: [
      'advanced.abruptChange',
      'advanced.crossSpectrum',
    ],
  },
  {
    id: 'compare',
    label: '对比分析',
    featureIds: ['compare.multiSeries', 'compare.crossFile'],
  },
  {
    id: 'agent',
    label: 'Agent',
    featureIds: ['agent.open'],
  },
]

export function getGroupFeatures(groupId: ToolbarGroupId): FeatureDefinition[] {
  const group = TOOLBAR_GROUPS.find((candidate) => candidate.id === groupId)
  if (!group) {
    return []
  }
  return group.featureIds.flatMap((featureId) => {
    const feature = FEATURE_BY_ID.get(featureId)
    return feature ? [feature] : []
  })
}
