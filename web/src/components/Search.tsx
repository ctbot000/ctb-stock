import { keepPreviousData } from '@tanstack/react-query'
import { useCombobox } from 'downshift'
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router'
import { api, type Match } from '../api'

export function Search() {
  const navigate = useNavigate()
  const [text, setText] = useState('')
  const wanted = useSettled(text.trim(), 150)
  const { data, isError } = api.useQuery(
    'get',
    '/api/search',
    { params: { query: { q: wanted } } },
    { enabled: wanted !== '', placeholderData: keepPreviousData, staleTime: 60_000 },
  )
  const matches: Match[] = text.trim() ? (data ?? []) : []
  const { isOpen, highlightedIndex, getInputProps, getItemProps, getLabelProps, getMenuProps } = useCombobox({
    items: matches,
    inputValue: text,
    selectedItem: null,
    defaultHighlightedIndex: 0,
    itemToString: (match) => match?.name ?? '',
    onInputValueChange: ({ inputValue, type }) =>
      setText(type === useCombobox.stateChangeTypes.InputChange ? inputValue : ''),
    onSelectedItemChange: ({ selectedItem }) => {
      if (selectedItem) navigate(`/stocks/${encodeURIComponent(selectedItem.symbol)}`)
    },
  })
  const settled = wanted === text.trim() && data !== undefined
  return (
    <div className="search" role="search">
      <label className="hidden" {...getLabelProps()}>
        Find a stock
      </label>
      <input {...getInputProps({ type: 'search', placeholder: 'Find a stock', spellCheck: false, enterKeyHint: 'go' })} />
      <div className="matches" hidden={!isOpen || !text.trim() || (!matches.length && !settled && !isError)}>
        <ul {...getMenuProps()}>
          {isOpen &&
            matches.map((match, index) => (
              <li
                key={match.symbol}
                className={index === highlightedIndex ? 'highlighted' : undefined}
                {...getItemProps({ item: match, index })}
              >
                <span>{match.name}</span>
                <small>
                  {match.symbol} · {match.exchange}
                </small>
              </li>
            ))}
        </ul>
        {isOpen && !matches.length && (
          <p>
            {isError
              ? 'Search does not work right now.'
              : `Nothing found for “${text.trim()}”. Smaller Korean companies go by their Korean name or six-digit code.`}
          </p>
        )}
      </div>
    </div>
  )
}

/** A value, once it has stopped changing for a while. */
function useSettled(value: string, delay: number): string {
  const [settled, setSettled] = useState(value)
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), delay)
    return () => clearTimeout(timer)
  }, [value, delay])
  return settled
}
