export interface PasswordCheckResult {
  minLength: boolean;
  maxBytes: boolean;
  hasUpperAndLower: boolean;
  hasDigit: boolean;
  hasSymbol: boolean;
  noPersonalInfo: boolean;
  isValid: boolean;
  score: number; // 0 to 4
  label: 'Weak' | 'Fair' | 'Good' | 'Strong';
}

export function evaluatePassword(
  password: string,
  disallowTerms: string[] = []
): PasswordCheckResult {
  const byteLength = new TextEncoder().encode(password).length;
  const minLength = password.length >= 12;
  const maxBytes = byteLength <= 72;
  const hasUpperAndLower = /[A-Z]/.test(password) && /[a-z]/.test(password);
  const hasDigit = /\d/.test(password);
  const hasSymbol = /[^A-Za-z0-9]/.test(password);

  const lowerPassword = password.toLowerCase();
  const normalizedTerms = disallowTerms
    .map((t) => t.trim().toLowerCase())
    .filter((t) => t.length >= 3);

  const noPersonalInfo =
    password.length === 0 ||
    normalizedTerms.every((term) => !lowerPassword.includes(term));

  const passedRules = [minLength, hasUpperAndLower, hasDigit, hasSymbol].filter(Boolean).length;

  let score = 0;
  if (password.length > 0) {
    score = Math.min(4, passedRules);
    if (password.length >= 16 && passedRules === 4 && noPersonalInfo) {
      score = 4;
    } else if (passedRules === 4 && password.length < 14) {
      score = 3;
    }
  }

  const label: PasswordCheckResult['label'] =
    score <= 1 ? 'Weak' : score === 2 ? 'Fair' : score === 3 ? 'Good' : 'Strong';

  const isValid =
    minLength && maxBytes && hasUpperAndLower && hasDigit && hasSymbol;

  return {
    minLength,
    maxBytes,
    hasUpperAndLower,
    hasDigit,
    hasSymbol,
    noPersonalInfo,
    isValid,
    score,
    label,
  };
}

export const PUBLIC_EMAIL_DOMAINS = new Set([
  'gmail.com',
  'googlemail.com',
  'yahoo.com',
  'yahoo.co.in',
  'outlook.com',
  'hotmail.com',
  'live.com',
  'icloud.com',
  'me.com',
  'aol.com',
  'proton.me',
  'protonmail.com',
  'zoho.com',
  'yandex.com',
]);

export function extractDomain(email: string): string {
  const parts = email.trim().toLowerCase().split('@');
  return parts.length === 2 ? parts[1] : '';
}

export function isPublicEmailDomain(domain: string): boolean {
  return PUBLIC_EMAIL_DOMAINS.has(domain.trim().toLowerCase());
}
