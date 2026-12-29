import { cleanField, loadSender, saveSender, senderPayload, LIMITS } from './sender';

beforeEach(() => {
  window.localStorage.clear();
});

test('a field becomes one trimmed line', () => {
  expect(cleanField('  Ayush \n  Tomar\t', 60)).toBe('Ayush Tomar');
});

test('brackets and braces are removed', () => {
  expect(cleanField('[Your Name]', 60)).toBe('Your Name');
  expect(cleanField('A<b>C{d}', 60)).toBe('AbCd');
});

test('invisible characters are removed without splitting a word', () => {
  expect(cleanField('A\u200bB', 60)).toBe('AB');
});

test('length is capped', () => {
  expect(cleanField('x'.repeat(100), LIMITS.name)).toHaveLength(60);
});

test('non-strings give an empty string', () => {
  expect(cleanField(null, 60)).toBe('');
  expect(cleanField(5, 60)).toBe('');
});

test('blank fields are left out of the request', () => {
  expect(senderPayload({ name: '  ', product: '' })).toEqual({});
  expect(senderPayload(null)).toEqual({});
});

test('filled fields are sent cleaned', () => {
  expect(senderPayload({ name: ' Ayush [T] ', product: 'an invoicing tool' })).toEqual({
    sender_name: 'Ayush T',
    sender_product: 'an invoicing tool',
  });
});

test('saved settings are loaded back', () => {
  saveSender({ name: 'Ayush', product: 'an invoicing tool' });
  expect(loadSender()).toEqual({ name: 'Ayush', product: 'an invoicing tool' });
});

test('nothing saved, corrupt data and wrong types give empty settings', () => {
  expect(loadSender()).toEqual({ name: '', product: '' });
  window.localStorage.setItem('salesagent_sender', '{not json');
  expect(loadSender()).toEqual({ name: '', product: '' });
  window.localStorage.setItem('salesagent_sender', JSON.stringify({ name: 5, product: ['x'] }));
  expect(loadSender()).toEqual({ name: '', product: '' });
});

test('loaded values are capped', () => {
  window.localStorage.setItem('salesagent_sender', JSON.stringify({ name: 'x'.repeat(500), product: 'y'.repeat(500) }));
  const loaded = loadSender();
  expect(loaded.name).toHaveLength(60);
  expect(loaded.product).toHaveLength(200);
});