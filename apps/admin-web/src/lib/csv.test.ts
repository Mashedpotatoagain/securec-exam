import { describe, expect, it } from 'vitest';
import { buildCredentialsCsv, buildCsv, credentialsFileName, escapeCell, neutraliseCell } from './csv';

describe('formula neutralisation', () => {
  it.each(['=', '+', '-', '@'])('prefixes a cell that begins with %s so a spreadsheet shows it as text', (trigger) => {
    expect(neutraliseCell(`${trigger}SUM(A1:A9)`)).toBe(`'${trigger}SUM(A1:A9)`);
  });

  it('also neutralises cells that begin with a tab or a carriage return', () => {
    expect(neutraliseCell('\t=1+1')).toBe("'\t=1+1");
    expect(neutraliseCell('\r=1+1')).toBe("'\r=1+1");
  });

  it('leaves ordinary values alone, including triggers that are not first', () => {
    expect(neutraliseCell('Asha Rao')).toBe('Asha Rao');
    expect(neutraliseCell('a=b')).toBe('a=b');
    expect(neutraliseCell('cs001@college.edu')).toBe('cs001@college.edu');
    expect(neutraliseCell('ABCD-EFGH-JKLM')).toBe('ABCD-EFGH-JKLM');
    expect(neutraliseCell('')).toBe('');
  });
});

describe('escaping', () => {
  it('quotes cells that contain commas, quotes or line breaks', () => {
    expect(escapeCell('Rao, Asha')).toBe('"Rao, Asha"');
    expect(escapeCell('He said "hi"')).toBe('"He said ""hi"""');
    expect(escapeCell('line one\nline two')).toBe('"line one\nline two"');
  });

  it('renders missing values as empty and numbers as written', () => {
    expect(escapeCell(null)).toBe('');
    expect(escapeCell(undefined)).toBe('');
    expect(escapeCell(42)).toBe('42');
    expect(escapeCell(false)).toBe('false');
  });

  it('neutralises before quoting, so a dangerous cell with a comma is both', () => {
    expect(escapeCell('=HYPERLINK("http://evil.example","x"),1')).toBe('"\'=HYPERLINK(""http://evil.example"",""x""),1"');
  });

  it('neutralises a negative number written as text', () => {
    expect(escapeCell('-1+cmd')).toBe("'-1+cmd");
    expect(escapeCell(-5)).toBe("'-5");
  });
});

describe('credentials CSV', () => {
  const credentials = [
    { roll_number: 'CS001', name: 'Asha Rao', email: 'cs001@college.edu', credential: 'ABCD-EFGH-JKLM' },
    { roll_number: 'CS002', name: '=cmd|\' /C calc\'!A0', email: 'cs002@college.edu', credential: 'MNPQ-RSTU-VWXY' },
    { roll_number: '+CS003', name: 'Khan, Bilal', email: '@cs003', credential: '-WXYZ-1234' },
  ];

  it('writes a header row, one row per student and CRLF line endings', () => {
    const csv = buildCredentialsCsv(credentials);
    const lines = csv.split('\r\n');
    expect(lines[0]).toBe('roll_number,name,email,credential');
    expect(lines[1]).toBe('CS001,Asha Rao,cs001@college.edu,ABCD-EFGH-JKLM');
    expect(lines).toHaveLength(5); // header, three rows, trailing empty string after the final CRLF
    expect(lines[4]).toBe('');
  });

  it('neutralises every cell that would start a formula', () => {
    const lines = buildCredentialsCsv(credentials).split('\r\n');
    expect(lines[2]).toBe("CS002,'=cmd|' /C calc'!A0,cs002@college.edu,MNPQ-RSTU-VWXY");
    expect(lines[3]).toBe("'+CS003,\"Khan, Bilal\",'@cs003,'-WXYZ-1234");
    for (const line of lines.slice(1, 4)) {
      for (const cell of line.split(',')) expect(/^"?[=+\-@]/.test(cell)).toBe(false);
    }
  });

  it('writes only the header for an empty list', () => {
    expect(buildCredentialsCsv([])).toBe('roll_number,name,email,credential\r\n');
  });

  it('builds generic CSV the same way', () => {
    expect(buildCsv(['a', 'b'], [[1, 'x,y'], [null, '@z']])).toBe('a,b\r\n1,"x,y"\r\n,\'@z\r\n');
  });

  it('names the file after the examination without unsafe characters', () => {
    const name = credentialsFileName('Mid-term: C / Pointers?', new Date('2026-03-01T09:05:00Z'));
    expect(name).toBe('Mid-term-C-Pointers-credentials-20260301-0905.csv');
    expect(credentialsFileName('***', new Date('2026-03-01T09:05:00Z'))).toBe('examination-credentials-20260301-0905.csv');
  });
});
