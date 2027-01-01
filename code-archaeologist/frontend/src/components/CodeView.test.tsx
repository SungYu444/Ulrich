import { render, screen } from '@testing-library/react'
import { beforeAll, describe, expect, it } from 'vitest'
import { CodeView } from './CodeView'

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as typeof ResizeObserver
})

describe('CodeView', () => {
  it('highlights keywords without interpreting repository text as HTML', () => {
    render(
      <CodeView
        content={'def export_notes():\n    return "<img src=x onerror=alert(1)>"\n'}
        selection={null}
        label="Source of export.py"
        language="python"
      />,
    )
    expect(screen.getByText('def')).toHaveClass('tok-keyword')
    expect(document.querySelector('img')).toBeNull()
    expect(screen.getByText('"<img src=x onerror=alert(1)>"')).toBeInTheDocument()
  })
})
