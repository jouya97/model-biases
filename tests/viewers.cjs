// Exercise generated scripts without a browser, network connection or npm dependencies.
// Only the DOM features used by the selectors and renderer are simulated here.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

class Element {
  dataset = {};
  style = {};
  children = [];
  listeners = {};
  getContext() { return null; }
  getBoundingClientRect() { return {width: this.width ?? 760}; }
  appendChild(node) { this.children.push(node); }
  replaceChildren() { this.children = []; }
  setAttribute() {}
  addEventListener(type, callback) { this.listeners[type] = callback; }
  dispatchEvent(event) { this.listeners[event.type](); }
  get options() {
    return this.children.flatMap(child => child.children.length ? child.children : [child]);
  }
}

const sections = fs.readdirSync('figures/sections').filter(s => s.endsWith('.html'));
assert.equal(sections.length, 10);
let checks = 0;
for (const file of ['questions.html', 'table.html', ...sections.map(s => 'sections/' + s)]) {
  const html = fs.readFileSync('figures/' + file, 'utf8');
  const selector = new Element(), plot = new Element(), body = new Element();
  const detail = new Element();
  const elements = {
    'select': selector, '#choice61': selector, '.study-plot': plot,
    '#body61': body, '.study-detail': detail
  };
  const querySelector = key => elements[key] ??= new Element();
  const document = {
    createElement: () => new Element(), getElementById: () => ({querySelector}), querySelector
  };
  const context = vm.createContext({
    document, window: new Element(), Event, location: {hash: '#Q29'},
    ResizeObserver: class { observe() {} }
  });
  for (const [, script] of html.matchAll(/<script>([\s\S]*?)<\/script>/g)) {
    vm.runInContext(script, context, {filename: file});
  }
  if (!file.includes('/')) {
    assert.equal(selector.options.length, 61);
    assert.equal(selector.value, 'Q29');
  }
  if (!selector.options.length) {
    assert.equal(file, 'sections/topics.html');
    assert.match(plot.innerHTML, /<svg/);
  }
  for (const option of selector.options) {
    for (const width of [320, 760]) {
      plot.width = width;
      selector.value = option.value;
      selector.dispatchEvent(new Event('change'));
      if (file === 'table.html') {
        assert.equal(body.children.length, 10);
      } else {
        assert.match(plot.innerHTML, /<svg/);
        assert.doesNotMatch(plot.innerHTML, /NaN|undefined|="-?Infinity"/);
        if (option.value !== 'comparison') {
          assert.ok(plot.innerHTML.includes(option.value + ' · '));
          assert.ok(detail.children.length >= 1);
        }
      }
      checks++;
    }
  }
}
console.log('Passed ' + checks + ' selector and width checks.');
