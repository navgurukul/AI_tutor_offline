// The API's routes (openapi.yaml). Relative, so the same build works behind the Vite proxy in
// development and served by tutor-api when packaged (03 §1).
const API = '/api/v1';

export const paths = {
  sessions: `${API}/sessions`,
  turns: (sessionId: string) => `${API}/sessions/${sessionId}/turns`,
};
