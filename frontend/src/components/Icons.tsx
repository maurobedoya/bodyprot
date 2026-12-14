/** Thin line icons (24px grid, 1.5 stroke) used across the app. */
const PATHS: Record<string, string> = {
  atlas: 'M12 4.5a2 2 0 1 0 0 .01M8 9.5h8M12 9.5v5M9.5 20l2.5-5.5 2.5 5.5M7 9.5 5.5 14M17 9.5l1.5 4.5',
  protein: 'M12 3.5 19.5 8v8L12 20.5 4.5 16V8L12 3.5ZM12 3.5V12m0 0 7.5-4M12 12l-7.5-4M12 12v8.5',
  evidence: 'M8 6.5h11M8 12h11M8 17.5h11M4.5 6.5h.01M4.5 12h.01M4.5 17.5h.01',
  ask: 'M5 5.5h14v10H10l-4 3.5v-3.5H5v-10ZM9 10.5h.01M12 10.5h.01M15 10.5h.01',
  compare: 'M7 4.5v15M17 4.5v15M4 8.5l3-4 3 4M14 15.5l3 4 3-4',
  history: 'M4.5 12a7.5 7.5 0 1 0 2.2-5.3L4.5 9M4.5 4.5V9H9M12 8v4.5l3 2',
  usage: 'M5 19.5V13M10 19.5V9M15 19.5V5M20 19.5v-8M3.5 19.5h17',
  folder: 'M3.5 7V18a1.5 1.5 0 0 0 1.5 1.5h14a1.5 1.5 0 0 0 1.5-1.5V9.5A1.5 1.5 0 0 0 19 8h-7l-2-2.5H5A1.5 1.5 0 0 0 3.5 7Z',
  arrow: 'M5 12h14M13.5 6.5 19 12l-5.5 5.5',
  chevron: 'M9 6l6 6-6 6',
  sliders: 'M4.5 7h9M17.5 7h2M4.5 17h2M10.5 17h9M15.5 5v4M8.5 15v4',
  plus: 'M12 5.5v13M5.5 12h13',
  close: 'M6.5 6.5l11 11M17.5 6.5l-11 11',
  check: 'M5 12.5l4.5 4.5L19 7.5',
  search: 'M10.5 4.5a6 6 0 1 1 0 12 6 6 0 0 1 0-12ZM15 15l4.5 4.5',
  family: 'M12 4.5v4M12 8.5H6.5v3M12 8.5h5.5v3M6.5 11.5a2 2 0 1 0 0 4 2 2 0 0 0 0-4ZM17.5 11.5a2 2 0 1 0 0 4 2 2 0 0 0 0-4ZM12 11.5v3M12 14.5a2 2 0 1 0 0 4 2 2 0 0 0 0-4Z',
}

export function Icon({ name, size = 18 }: { name: keyof typeof PATHS | string; size?: number }) {
  return (
    <svg
      className="icon"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={PATHS[name] ?? ''} />
    </svg>
  )
}
