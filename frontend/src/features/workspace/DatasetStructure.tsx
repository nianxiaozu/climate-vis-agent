import { Empty, Table, Tabs } from 'antd'
import type { TableProps } from 'antd'

import type {
  DatasetMetadata,
  JsonValue,
  VariableMetadata,
} from '../../api/types'
import styles from './workspace.module.css'

function formatShape(shape: number[]): string {
  return shape.length > 0 ? shape.join(' × ') : '标量'
}

function AttributeValue({ value }: { value: JsonValue }) {
  if (value === null) {
    return <span className={styles.attributeNull}>null</span>
  }
  if (typeof value === 'string') {
    return <span>{value}</span>
  }
  if (typeof value === 'number' || typeof value === 'boolean') {
    return <code className={styles.attributeScalar}>{String(value)}</code>
  }
  return (
    <pre className={styles.attributeComplex}>
      {JSON.stringify(value, null, 2)}
    </pre>
  )
}

function AttributesBlock({
  attributes,
  emptyText,
}: {
  attributes: Record<string, JsonValue>
  emptyText: string
}) {
  const entries = Object.entries(attributes)
  if (entries.length === 0) {
    return <p className={styles.mutedText}>{emptyText}</p>
  }

  return (
    <dl className={styles.attributeList}>
      {entries.map(([key, value]) => (
        <div className={styles.attributeRow} key={key}>
          <dt className={styles.attributeKey}>{key}</dt>
          <dd className={styles.attributeValue}>
            <AttributeValue value={value} />
          </dd>
        </div>
      ))}
    </dl>
  )
}

const variableColumns: TableProps<VariableMetadata>['columns'] = [
  {
    title: '名称',
    dataIndex: 'name',
    key: 'name',
    width: 190,
    render: (name: string) => (
      <span className={styles.variableName}>{name}</span>
    ),
  },
  {
    title: '数据类型',
    dataIndex: 'dtype',
    key: 'dtype',
    width: 130,
    render: (dtype: string) => (
      <code className={styles.dtypeValue}>{dtype}</code>
    ),
  },
  {
    title: '维度',
    dataIndex: 'dimensions',
    key: 'dimensions',
    render: (dimensions: string[]) =>
      dimensions.length > 0 ? (
        <span className={styles.dimensionTags}>
          {dimensions.map((dimension) => (
            <span className={styles.dimensionTag} key={dimension}>
              {dimension}
            </span>
          ))}
        </span>
      ) : (
        <span className={styles.mutedText}>标量</span>
      ),
  },
  {
    title: '形状',
    dataIndex: 'shape',
    key: 'shape',
    width: 130,
    render: (shape: number[]) => (
      <code className={styles.shapeValue}>{formatShape(shape)}</code>
    ),
  },
  {
    title: '属性',
    key: 'attributes',
    width: 80,
    render: (_, record) => (
      <span className={styles.attributeCount}>
        {Object.keys(record.attributes).length} 项
      </span>
    ),
  },
]

function VariableTable({
  rows,
  emptyText,
}: {
  rows: VariableMetadata[]
  emptyText: string
}) {
  return (
    <Table<VariableMetadata>
      className={styles.structureTable}
      columns={variableColumns}
      dataSource={rows}
      rowKey="name"
      pagination={false}
      size="small"
      scroll={{ x: 620 }}
      locale={{ emptyText: <span className={styles.mutedText}>{emptyText}</span> }}
      expandable={{
        rowExpandable: (record) =>
          Object.keys(record.attributes).length > 0,
        expandedRowRender: (record) => (
          <div className={styles.expandedAttributes}>
            <AttributesBlock
              attributes={record.attributes}
              emptyText="没有属性"
            />
          </div>
        ),
      }}
    />
  )
}

export function DatasetStructure({
  metadata,
}: {
  metadata: DatasetMetadata
}) {
  const dimensionEntries = Object.entries(metadata.dimensions)
  const stats = [
    { label: '维度', value: dimensionEntries.length },
    { label: '数据变量', value: metadata.variables.length },
    { label: '坐标', value: metadata.coordinates.length },
    { label: '全局属性', value: Object.keys(metadata.attributes).length },
  ]

  return (
    <div className={styles.structureBody}>
      <div className={styles.statsRow} aria-label="数据集统计">
        {stats.map((stat) => (
          <div className={styles.statItem} key={stat.label}>
            <span className={styles.statValue}>{stat.value}</span>
            <span className={styles.statLabel}>{stat.label}</span>
          </div>
        ))}
      </div>

      <section className={styles.dimensionSection} aria-labelledby="dimensions-title">
        <div className={styles.sectionHeading}>
          <h3 id="dimensions-title">维度大小</h3>
          <span className={styles.sectionCount}>
            {dimensionEntries.length} 项
          </span>
        </div>
        {dimensionEntries.length > 0 ? (
          <div className={styles.dimensionList}>
            {dimensionEntries.map(([name, size]) => (
              <span className={styles.dimensionChip} key={name}>
                <span className={styles.dimensionName}>{name}</span>
                <span className={styles.dimensionSize}>
                  {size.toLocaleString()}
                </span>
              </span>
            ))}
          </div>
        ) : (
          <p className={styles.mutedText}>没有维度信息</p>
        )}
      </section>

      <Tabs
        className={styles.structureTabs}
        defaultActiveKey="variables"
        items={[
          {
            key: 'variables',
            label: `数据变量 ${metadata.variables.length}`,
            children: (
              <VariableTable
                rows={metadata.variables}
                emptyText="该数据集没有数据变量"
              />
            ),
          },
          {
            key: 'coordinates',
            label: `坐标 ${metadata.coordinates.length}`,
            children: (
              <VariableTable
                rows={metadata.coordinates}
                emptyText="该数据集没有坐标"
              />
            ),
          },
          {
            key: 'attributes',
            label: `全局属性 ${Object.keys(metadata.attributes).length}`,
            children: (
              <AttributesBlock
                attributes={metadata.attributes}
                emptyText="该数据集没有全局属性"
              />
            ),
          },
        ]}
      />
      {metadata.variables.length === 0 && metadata.coordinates.length === 0 ? (
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description="该数据集没有可显示的变量或坐标"
        />
      ) : null}
    </div>
  )
}
