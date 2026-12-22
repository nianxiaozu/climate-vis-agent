import { Button } from 'antd'
import type { ButtonProps } from 'antd'
import {
  cloneElement,
  isValidElement,
  type ReactNode,
} from 'react'

export type AppButtonVariant = 'primary' | 'default' | 'text'

interface AppButtonProps extends Omit<ButtonProps, 'type' | 'variant'> {
  variant?: AppButtonVariant
}

function decorativeIcon(icon: ReactNode): ReactNode {
  if (isValidElement<{ 'aria-hidden'?: boolean }>(icon)) {
    return cloneElement(icon, { 'aria-hidden': true })
  }
  return icon
}

export function AppButton({
  variant = 'default',
  icon,
  ...props
}: AppButtonProps) {
  const type = variant === 'primary' ? 'primary' : variant === 'text' ? 'text' : 'default'
  return <Button {...props} icon={decorativeIcon(icon)} type={type} />
}
