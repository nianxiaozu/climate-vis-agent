export const colors = {
  primary: '#116354',
  primaryHover: '#0D4C41',
  primaryLight: '#E2F2EC',
  background: '#FFFFFF',
  backgroundSecondary: '#F2F6F4',
  backgroundHover: '#E9F0EE',
  border: '#DCE6E2',
  borderStrong: '#C5D5CF',
  textPrimary: '#182D32',
  textSecondary: '#506767',
  textDisabled: '#7D8D8A',
  textPlaceholder: '#637571',
  success: '#1C7D58',
  warning: '#A56921',
  danger: '#B44742',
} as const

export const spacing = {
  0: 0,
  1: 4,
  2: 8,
  3: 12,
  4: 16,
  5: 20,
  6: 24,
  8: 32,
  10: 40,
} as const

export const fontSizes = {
  xs: 11,
  sm: 12,
  md: 13,
  base: 14,
  lg: 16,
  xl: 18,
  pageTitle: 22,
} as const

export const radii = {
  sm: 5,
  md: 8,
  lg: 12,
} as const

export const layout = {
  toolbarHeight: 56,
  sidebarWidth: 240,
  sidebarCollapsedWidth: 48,
  controlHeight: 32,
  compactControlHeight: 28,
  pagePadding: 20,
  contentGap: 16,
} as const

export const typography = {
  fontFamily:
    "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif",
  monoFontFamily:
    "'SFMono-Regular', 'Cascadia Code', 'JetBrains Mono', Consolas, monospace",
} as const

export const motion = {
  fast: 140,
} as const

export const chart = {
  background: colors.background,
  grid: colors.border,
  axis: colors.borderStrong,
  label: colors.textSecondary,
  palette: [
    colors.primary,
    '#3678AD',
    colors.warning,
    '#7756A1',
    colors.danger,
  ],
} as const

export const tokens = {
  colors,
  spacing,
  fontSizes,
  radii,
  layout,
  typography,
  motion,
  chart,
} as const
