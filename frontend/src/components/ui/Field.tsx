import {
  useId,
  useState,
  type InputHTMLAttributes,
  type ReactNode,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from 'react'
import { cn } from '../../lib/cn'
import { Icon } from './Icon'
import { inputClasses } from './styles'

interface FieldShellProps {
  id: string
  label: ReactNode
  hint?: ReactNode
  error?: string | null
  labelAside?: ReactNode
  children: ReactNode
}

/** Label, control, hint and error, wired together for screen readers. */
export function FieldShell({ id, label, hint, error, labelAside, children }: FieldShellProps) {
  return (
    <div className="flex flex-col gap-gutter-xs">
      <div className="flex items-center justify-between gap-gutter-sm">
        <label htmlFor={id} className="font-label text-label-lg text-light-on-surface">
          {label}
        </label>
        {labelAside}
      </div>
      {children}
      {hint && !error ? (
        <span id={`${id}-hint`} className="font-body text-body-md text-light-on-surface-variant">
          {hint}
        </span>
      ) : null}
      {error ? (
        <span id={`${id}-error`} role="alert" className="font-body text-body-md text-light-error">
          {error}
        </span>
      ) : null}
    </div>
  )
}

function describedBy(id: string, hint: unknown, error: unknown): string | undefined {
  if (error) return `${id}-error`
  if (hint) return `${id}-hint`
  return undefined
}

export interface TextFieldProps extends Omit<InputHTMLAttributes<HTMLInputElement>, 'id'> {
  label: ReactNode
  hint?: ReactNode
  error?: string | null
  icon?: string
  labelAside?: ReactNode
  trailing?: ReactNode
}

export function TextField({ label, hint, error, icon, labelAside, trailing, className, ...rest }: TextFieldProps) {
  const id = useId()
  return (
    <FieldShell id={id} label={label} hint={hint} error={error} labelAside={labelAside}>
      <div className="relative flex items-center">
        {icon ? (
          <Icon name={icon} className="absolute left-3 text-[18px] text-light-on-surface-variant" />
        ) : null}
        <input
          id={id}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy(id, hint, error)}
          className={cn(
            inputClasses,
            icon ? 'pl-10' : false,
            trailing ? 'pr-10' : false,
            error && 'border-light-error',
            className,
          )}
          {...rest}
        />
        {trailing ? <span className="absolute right-3 flex items-center">{trailing}</span> : null}
      </div>
    </FieldShell>
  )
}

export function PasswordField(props: Omit<TextFieldProps, 'type' | 'trailing'>) {
  const [visible, setVisible] = useState(false)
  return (
    <TextField
      {...props}
      type={visible ? 'text' : 'password'}
      icon={props.icon ?? 'key'}
      trailing={
        <button
          type="button"
          onClick={() => setVisible((v) => !v)}
          aria-label={visible ? 'Hide password' : 'Show password'}
          aria-pressed={visible}
          className="text-light-on-surface-variant hover:text-light-on-surface"
        >
          <Icon name={visible ? 'visibility_off' : 'visibility'} className="text-[18px]" />
        </button>
      }
    />
  )
}

export interface SelectFieldProps extends Omit<SelectHTMLAttributes<HTMLSelectElement>, 'id'> {
  label: ReactNode
  hint?: ReactNode
  error?: string | null
  children: ReactNode
}

export function SelectField({ label, hint, error, className, children, ...rest }: SelectFieldProps) {
  const id = useId()
  return (
    <FieldShell id={id} label={label} hint={hint} error={error}>
      <select
        id={id}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy(id, hint, error)}
        className={cn(inputClasses, error && 'border-light-error', className)}
        {...rest}
      >
        {children}
      </select>
    </FieldShell>
  )
}

export interface TextAreaFieldProps extends Omit<TextareaHTMLAttributes<HTMLTextAreaElement>, 'id'> {
  label: ReactNode
  hint?: ReactNode
  error?: string | null
}

export function TextAreaField({ label, hint, error, className, ...rest }: TextAreaFieldProps) {
  const id = useId()
  return (
    <FieldShell id={id} label={label} hint={hint} error={error}>
      <textarea
        id={id}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy(id, hint, error)}
        className={cn(inputClasses, error && 'border-light-error', className)}
        {...rest}
      />
    </FieldShell>
  )
}

export interface CheckboxCardProps extends Omit<InputHTMLAttributes<HTMLInputElement>, 'id' | 'type'> {
  label: ReactNode
  description?: ReactNode
}

/** The samples' "label + description + checkbox" row (e.g. "I am also participating"). */
export function CheckboxCard({ label, description, className, ...rest }: CheckboxCardProps) {
  const id = useId()
  return (
    <label
      htmlFor={id}
      className={cn(
        'flex cursor-pointer items-center justify-between gap-gutter-md rounded-md border border-light-outline-variant bg-light-surface-container-low p-gutter-md',
        className,
      )}
    >
      <span>
        <span className="block font-label text-label-lg text-light-on-surface">{label}</span>
        {description ? (
          <span className="block font-body text-body-md text-light-on-surface-variant">{description}</span>
        ) : null}
      </span>
      <input
        id={id}
        type="checkbox"
        className="h-5 w-5 rounded text-light-primary focus:ring-light-primary"
        {...rest}
      />
    </label>
  )
}
