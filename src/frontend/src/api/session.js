// Holds the two pieces of session state that are NOT secrets the browser keeps for us:
// the CSRF token (returned by sign-in and /auth/me, kept in memory only, never in
// localStorage) and the handler to run when the server says the session is gone.
//
// The session itself is an HttpOnly cookie. JavaScript cannot read it.

let csrfToken = null
let sessionProblemHandler = () => {}

export const getCsrfToken = () => csrfToken
export const setCsrfToken = (token) => {
  csrfToken = typeof token === 'string' && token ? token : null
}
export const setSessionProblemHandler = (handler) => {
  sessionProblemHandler = handler
}
export const reportSessionProblem = (code) => sessionProblemHandler(code)
