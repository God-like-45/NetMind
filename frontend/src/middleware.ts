import { NextResponse } from 'next/server'
import type { NextRequest } from 'next/server'

/**
 * Route guard.
 *
 * The refresh token is an HttpOnly cookie scoped to the whole site, so the server can see
 * whether a session exists before a page renders. Without it the page would load, fire a
 * request, get a 401 and then redirect — a visible flash of an empty screen.
 *
 * This checks presence only. The API still verifies the token on every request.
 */
const PUBLIC_PATHS = ['/login', '/privacy', '/terms']

export function middleware(request: NextRequest) {
  const { pathname } = request.nextUrl

  if (PUBLIC_PATHS.some((path) => pathname === path || pathname.startsWith(`${path}/`))) {
    return NextResponse.next()
  }

  if (!request.cookies.has('netmind_refresh')) {
    const url = request.nextUrl.clone()
    url.pathname = '/login'
    url.search = ''
    return NextResponse.redirect(url)
  }

  return NextResponse.next()
}

export const config = {
  matcher: ['/((?!_next/static|_next/image|favicon.ico|.*\\.svg$).*)'],
}
