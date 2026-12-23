/** Pretend the browser holds a session: the readable CSRF cookie is what the app looks at (the real session cookies are HttpOnly). */
export function signIn(): void {
  document.cookie = 'snip_csrf=test-csrf-token; path=/';
}

export function signOut(): void {
  document.cookie = 'snip_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/';
}
