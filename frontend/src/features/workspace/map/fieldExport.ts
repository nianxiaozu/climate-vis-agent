import type { ChartData } from '../../../components/charts/chartData'
import type { SpatialField } from './field'

export function fieldExport(
  { lat, lon, values, units }: SpatialField,
  variable: string,
  filename: string,
  attributes?: ChartData['attributes'],
): ChartData {
  return {
    filename,
    axes: [{ name: 'lat', values: lat, units: 'degrees_north' }, { name: 'lon', values: lon, units: 'degrees_east' }],
    fields: [{ name: variable, values, units }],
    attributes,
  }
}
