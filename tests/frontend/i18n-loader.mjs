// Loads the interface strings into a test's vm context the way index.html does: i18n.js and the
// Vietnamese catalog run before any app script. Pass a language to switch the context to it afterwards.
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const file = name => [name, readFileSync(new URL(`../../${name}`, import.meta.url), 'utf8')];
const SCRIPTS = [file('static/i18n.js'), file('static/locales/vi.js'), file('static/locales/en.js')];

export function loadStrings(context, language = '') {
    for (const [filename, source] of SCRIPTS) vm.runInContext(source, context, {filename});
    if (language) vm.runInContext(`window.VietSubI18n.setLanguage(${JSON.stringify(language)})`, context);
}
