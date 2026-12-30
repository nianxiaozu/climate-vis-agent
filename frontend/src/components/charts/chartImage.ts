const CAPTURE_ELEMENTS = 'canvas, svg[data-chart-layer], [data-chart-text], [data-chart-fill], [data-chart-outline]'

async function drawSvg(context: CanvasRenderingContext2D, element: SVGSVGElement, x: number, y: number, width: number, height: number) {
  const svg = element.cloneNode(true) as SVGSVGElement
  svg.setAttribute('width', String(width))
  svg.setAttribute('height', String(height))
  const url = URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(svg)], { type: 'image/svg+xml' }))
  try {
    const image = new Image()
    image.src = url
    await image.decode()
    context.drawImage(image, x, y, width, height)
  } finally {
    URL.revokeObjectURL(url)
  }
}

export async function chartPng(plot: HTMLElement, sharedColorbar?: HTMLElement | null): Promise<Blob> {
  const frame = plot.getBoundingClientRect()
  let right = frame.width
  let bottom = frame.height
  let left = 0
  let top = 0
  function layers(root: HTMLElement, offsetX: number, offsetY: number) {
    const bounds = root.getBoundingClientRect()
    return Array.from(root.querySelectorAll<HTMLElement | SVGSVGElement>(CAPTURE_ELEMENTS)).flatMap((element) => {
      const { x, y, width, height } = element.getBoundingClientRect()
      if (!width || !height) return []
      const px = x - bounds.x + offsetX
      const py = y - bounds.y + offsetY
      right = Math.max(right, px + width)
      bottom = Math.max(bottom, py + height)
      left = Math.min(left, px)
      top = Math.min(top, py)
      return [{ element, x: px, y: py, width, height }]
    })
  }

  const plotLayers = layers(plot, 0, 0)
  if (!plotLayers.some(({ element }) => element instanceof HTMLCanvasElement)) throw new Error('图表尚未完成绘制。')
  if (sharedColorbar) {
    const width = sharedColorbar.getBoundingClientRect().width
    plotLayers.push(...layers(sharedColorbar, (frame.width - width) / 2, bottom + 8))
  }

  const width = right - left + 16
  const height = bottom - top + 16
  const ratio = Math.min(2, 8192 / Math.max(width, height))
  const canvas = document.createElement('canvas')
  canvas.width = Math.ceil(width * ratio)
  canvas.height = Math.ceil(height * ratio)
  const context = canvas.getContext('2d')!
  context.scale(ratio, ratio)
  context.fillStyle = '#fff'
  context.fillRect(0, 0, width, height)
  context.translate(8 - left, 8 - top)
  for (const { element, x, y, width, height } of plotLayers) {
    if (element instanceof HTMLCanvasElement) {
      context.imageSmoothingEnabled = getComputedStyle(element).imageRendering !== 'pixelated'
      context.drawImage(element, x, y, width, height)
    } else if (element instanceof SVGSVGElement) {
      await drawSvg(context, element, x, y, width, height)
    } else {
      const style = getComputedStyle(element)
      if (element.hasAttribute('data-chart-fill')) {
        context.fillStyle = style.backgroundColor
        context.fillRect(x, y, width, height)
      }
      if (element.hasAttribute('data-chart-outline')) {
        context.strokeStyle = style.outlineColor
        context.strokeRect(x, y, width, height)
      }
      if (element.hasAttribute('data-chart-text')) {
        context.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`
        context.fillStyle = style.color
        context.textBaseline = 'middle'
        context.fillText(element.textContent ?? '', x, y + height / 2)
      }
    }
  }
  return new Promise((resolve, reject) => canvas.toBlob((blob) => {
    if (blob) resolve(blob)
    else reject(new Error('无法生成 PNG 图片。'))
  }))
}
