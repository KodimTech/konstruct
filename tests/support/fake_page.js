// A page without a browser: enough for the board's modules to draw on it, and for the tests to read what they drew.
class Fake {
  constructor(tag) { Object.assign(this, { tagName: tag.toUpperCase(), attributes: '', childNodes: [], dataset: {} }) }
  setAttribute(name, value) { this.attributes += ` ${name}="${value}"` }
  append(...nodes) { this.childNodes.push(...nodes.map(node => node instanceof Fake ? node : String(node))) }
  replaceChildren(...nodes) { this.childNodes = nodes }
  querySelector() { return new Fake('summary') }
  addEventListener() {}
  close() {}
  get text() { return this.childNodes.map(node => node.text ?? node).join(' ') }
  get html() { const tag = this.tagName.toLowerCase(); return `<${tag}${this.attributes}>${htmlOf(this.childNodes)}</${tag}>` }
}
const htmlOf = nodes => nodes.map(node => node.html ?? node.replace(/</g, '&lt;')).join('')
const textOf = nodes => nodes.map(node => node.text ?? node).join(' ')
const byId = {}
const fakes = { document: { createElement: tag => new Fake(tag), getElementById: id => byId[id] ??= new Fake('div') }, location: { hash: '' }, localStorage: {} }
for (const [name, value] of Object.entries(fakes)) Object.defineProperty(globalThis, name, { value, writable: true, configurable: true })

// The arguments of the test, and its answer.
const args = process.argv.slice(1).map(x => JSON.parse(x))
const answer = value => console.log(JSON.stringify(value))
