type Value = string | number | boolean | null
type Values = readonly (Value | Values)[]

export interface ChartData {
  filename?: string
  axes: readonly { name: string; values: readonly Value[]; units?: string | null }[]
  fields: readonly {
    name: string
    values: Values
    units?: string | null
    axes?: readonly number[]
  }[]
  attributes?: Record<string, string | number>
}

function isValues(value: Value | Values | undefined): value is Values {
  return Array.isArray(value)
}

function valueAt(values: Values, indices: readonly number[]): Value {
  let value: Value | Values | undefined = values
  for (const index of indices) {
    if (!isValues(value)) break
    value = value[index]
  }
  return isValues(value) ? null : value ?? null
}

function hasText(values: Values): boolean {
  return values.some((value) => isValues(value) ? hasText(value) : typeof value === 'string')
}

function* netcdfValues(values: Values, shape: number[], count: number): Generator<Value> {
  const indices = shape.map(() => 0)
  for (let i = 0; i < count; i++) {
    yield valueAt(values, indices)
    for (let dim = shape.length - 1; dim >= 0; dim--) {
      indices[dim]++
      if (indices[dim] < shape[dim]) break
      indices[dim] = 0
    }
  }
}

function csvCell(value: Value) {
  if (value === null) return ''
  if (typeof value !== 'string') return String(value)
  // 文本坐标和变量名可能来自上传文件，避免表格软件把它们当作公式。
  const text = /^[\t\r\n]|^\s*[=+@-]/.test(value) ? `'${value}` : value
  return /[",\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text
}

export function chartCsv({ axes, fields }: ChartData): Blob {
  const header = [...axes, ...fields].map(({ name }) => csvCell(name)).join(',')
  const chunks: string[] = ['\uFEFF', `${header}\r\n`]
  let rows: string[] = []
  const columns = axes[1]?.values.length ?? 1
  for (let row = 0; row < axes[0].values.length; row++) {
    for (let column = 0; column < columns; column++) {
      const indices = [row, column]
      const cells = [
        ...axes.map((axis, i) => axis.values[indices[i]]),
        ...fields.map((field) => valueAt(field.values, field.axes?.map((i) => indices[i]) ?? indices)),
      ]
      rows.push(`${cells.map(csvCell).join(',')}\r\n`)
      if (rows.length === 4096) {
        chunks.push(rows.join(''))
        rows = []
      }
    }
  }
  chunks.push(rows.join(''))
  return new Blob(chunks, { type: 'text/csv;charset=utf-8' })
}

// NetCDF Classic uses fixed-size dimensions, big-endian values and four-byte padding.
const NC_CHAR = 2
const NC_DOUBLE = 6
const NC_DIMENSION = 10
const NC_VARIABLE = 11
const NC_ATTRIBUTE = 12
const encoder = new TextEncoder()
const padded = (size: number) => Math.ceil(size / 4) * 4

function writeList<T>(header: number[], tag: number, values: readonly T[], write: (value: T) => void) {
  writeUint(header, values.length ? tag : 0)
  writeUint(header, values.length)
  values.forEach(write)
}

function writeUint(header: number[], value: number) {
  header.push((value >>> 24) & 255, (value >>> 16) & 255, (value >>> 8) & 255, value & 255)
}

function writeText(header: number[], text: string) {
  const bytes = encoder.encode(text)
  writeUint(header, bytes.length)
  for (const byte of bytes) header.push(byte)
  for (let i = bytes.length; i < padded(bytes.length); i++) header.push(0)
}

function writeAttributes(header: number[], attributes: Record<string, string | number>) {
  writeList(header, NC_ATTRIBUTE, Object.entries(attributes), ([name, value]) => {
    writeText(header, name)
    writeUint(header, typeof value === 'number' ? NC_DOUBLE : NC_CHAR)
    if (typeof value === 'number') {
      writeUint(header, 1)
      const bytes = new ArrayBuffer(8)
      new DataView(bytes).setFloat64(0, value)
      header.push(...new Uint8Array(bytes))
    } else {
      writeText(header, value)
    }
  })
}

export function chartNetcdf({ axes, fields, attributes = {} }: ChartData): Blob {
  const usedNames = new Set<string>()
  function uniqueName(label: string) {
    const clean = Array.from(label.normalize().trim().replace(/[^\p{L}\p{N}_-]/gu, '_')).slice(0, 60).join('')
    const base = /^[\p{L}_]/u.test(clean) ? clean : `data_${clean}`
    let name = base
    for (let i = 2; usedNames.has(name); i++) name = `${base}_${i}`
    usedNames.add(name)
    return name
  }

  const dimensions = axes.map((axis) => ({ name: uniqueName(axis.name), size: axis.values.length }))
  const variables = [
    ...axes.map((axis, i) => ({ ...axis, name: dimensions[i].name, label: axis.name, dims: [i] })),
    ...fields.map((field) => ({
      ...field, name: uniqueName(field.name), label: field.name, dims: field.axes ?? axes.map((_, i) => i),
    })),
  ].map(({ name, label, values, units, dims }) => {
    const dimsWithText = [...dims]
    const attrs: Record<string, string | number> = { ...(label !== name && { long_name: label }), ...(units && { units }) }
    const shape = dims.map((dim) => dimensions[dim].size)
    const count = shape.reduce((size, length) => size * length, 1)
    const text = hasText(values) ? Array.from(netcdfValues(values, shape, count),
      (value) => encoder.encode(value === null ? '' : String(value))) : null
    let width = 8
    if (text) {
      width = text.reduce((max, value) => Math.max(max, value.length), 1)
      dimsWithText.push(dimensions.length)
      dimensions.push({ name: uniqueName(`${name}_strlen`), size: width })
      attrs._Encoding = 'UTF-8'
    } else {
      attrs._FillValue = NaN
    }
    return { name, values, dims: dimsWithText, attrs, text, width, shape, count, size: padded(count * width) }
  })

  const header = [67, 68, 70, 1] // CDF\x01
  writeUint(header, 0) // 没有无限维度或记录变量。
  writeList(header, NC_DIMENSION, dimensions, ({ name, size }) => {
    writeText(header, name)
    writeUint(header, size)
  })
  writeAttributes(header, attributes)
  const offsets: number[] = []
  writeList(header, NC_VARIABLE, variables, ({ name, dims, attrs, text, size }) => {
    writeText(header, name)
    writeUint(header, dims.length)
    dims.forEach((dim) => writeUint(header, dim))
    writeAttributes(header, attrs)
    writeUint(header, text ? NC_CHAR : NC_DOUBLE)
    writeUint(header, size)
    offsets.push(header.length)
    writeUint(header, 0)
  })

  let begin = header.length
  const size = variables.reduce((total, variable) => total + variable.size, begin)
  if (size >= 2 ** 31) throw new Error('NetCDF Classic 文件大小超出支持范围。')
  const buffer = new ArrayBuffer(size)
  const bytes = new Uint8Array(buffer)
  const view = new DataView(buffer)
  bytes.set(header)
  variables.forEach(({ values, text, width, shape, count, size: byteCount }, i) => {
    view.setUint32(offsets[i], begin)
    if (text) {
      text.forEach((value, index) => bytes.set(value, begin + width * index))
    } else {
      let offset = begin
      for (const value of netcdfValues(values, shape, count)) {
        view.setFloat64(offset, value === null ? NaN : Number(value))
        offset += width
      }
    }
    begin += byteCount
  })
  return new Blob([buffer], { type: 'application/x-netcdf' })
}
