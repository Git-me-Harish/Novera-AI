/** Plan-limit boxes: empty text means "no limit"; anything else must be a whole number of at least 1. */
export const limitValue = (text: string): number | null => (text.trim() === '' ? null : Number(text));

export const limitInvalid = (text: string, min = 1) =>
  text.trim() !== '' && !(Number.isInteger(Number(text)) && Number(text) >= min);

export const limitText = (value: number | null | undefined) => (value == null ? '' : String(value));
