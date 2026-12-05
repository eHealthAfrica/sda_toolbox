// The "What's new" card on the start-up screen.
//
// It appears once, for a person whose browser last opened an OLDER version of the Toolbox, and only
// when this file has an entry for the version they are now on. To announce a release: raise "version"
// in package.json, then add an entry here under the same number. A version with no entry here shows
// nothing, so a small fix release never interrupts anyone. Keep it to two or three plain sentences an
// analyst can act on; the full list belongs in the Documentation.

export interface NewsItem {
  title: string
  body: string
}

export const WHATS_NEW: Record<string, NewsItem[]> = {
  '0.2.0': [
    {
      title: 'DIP Generator handles several states',
      body: 'Pick more than one state and get one PDF per team for each, in a single run.',
    },
    {
      title: 'Reliability report compares with before',
      body: 'The downloadable report now shows how the last 7, 30 or 90 days moved against the same number of days before.',
    },
  ],
}
