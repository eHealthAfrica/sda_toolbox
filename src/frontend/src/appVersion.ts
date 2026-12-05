import pkg from '../package.json'

/** The version in package.json: shown on the start-up screen, and what it compares to decide whether to show "What's new". */
export const APP_VERSION: string = pkg.version
