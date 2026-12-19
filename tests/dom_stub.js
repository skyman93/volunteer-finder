/* index.html 의 <script> 를 브라우저 없이 실행하기 위한 최소 DOM 스텁.
   레이아웃·스타일은 흉내 내지 않고, 스크립트가 만지는 API 만 채운다. */
(function () {
  function El(sel) {
    var text = '';
    var el = {
      _sel: sel || '',
      innerHTML: '',
      value: '',
      hidden: false,
      dataset: {},
      style: {},
      classList: { add: function () {}, remove: function () {}, contains: function () { return false; }, toggle: function () {} },
      children: [],
      _attrs: {},
      setAttribute: function (k, v) { this._attrs[k] = String(v); },
      getAttribute: function (k) { return Object.prototype.hasOwnProperty.call(this._attrs, k) ? this._attrs[k] : null; },
      removeAttribute: function (k) { delete this._attrs[k]; },
      addEventListener: function () {},
      removeEventListener: function () {},
      appendChild: function () {},
      focus: function () {},
      blur: function () {},
      click: function () {},
      scrollIntoView: function (opts) { this._scrolled = true; this._scrollOpts = opts || null; },
      closest: function () { return null; },
      querySelector: function (s) { return El(s); },
      querySelectorAll: function () { return []; }
    };
    Object.defineProperty(el, 'textContent', {
      get: function () { return text; },
      set: function (v) { text = String(v); },
      enumerable: true, configurable: true
    });
    return el;
  }

  var cache = {};
  var document = {
    querySelector: function (s) { if (!cache[s]) cache[s] = El(s); return cache[s]; },
    querySelectorAll: function () { return []; },
    getElementById: function (id) { return document.querySelector('#' + id); },
    addEventListener: function () {},
    removeEventListener: function () {},
    createElement: function (t) { return El(t); },
    body: { style: {} },
    documentElement: { style: {} },
    title: ''
  };

  function makeStorage() {
    var data = {};
    return new Proxy(data, {
      get: function (t, k) {
        if (k === 'getItem') return function (x) { return Object.prototype.hasOwnProperty.call(t, x) ? t[x] : null; };
        if (k === 'setItem') return function (x, v) { t[x] = String(v); };
        if (k === 'removeItem') return function (x) { delete t[x]; };
        if (k === 'clear') return function () { Object.keys(t).forEach(function (x) { delete t[x]; }); };
        if (k === 'key') return function (i) { return Object.keys(t)[i] || null; };
        if (typeof k === 'symbol') return undefined;
        return t[k];
      },
      set: function (t, k, v) { t[k] = v; return true; },
      has: function (t, k) { return Object.prototype.hasOwnProperty.call(t, k) || k === 'getItem' || k === 'setItem' || k === 'removeItem'; },
      ownKeys: function (t) { return Object.keys(t); },
      getOwnPropertyDescriptor: function (t, k) {
        return { value: t[k], enumerable: true, configurable: true, writable: true };
      }
    });
  }

  var fetches = [];
  function fakeChain() {
    var p = {
      then: function () { return p; },
      catch: function () { return p; },
      finally: function () { return p; }
    };
    return p;
  }

  var win = {
    initialData: undefined,
    scrollTo: function () {},
    matchMedia: function () { return { matches: false, addListener: function () {}, addEventListener: function () {} }; },
    addEventListener: function () {},
    location: { href: 'http://localhost/', search: '', hash: '' },
    __fetches: fetches
  };

  globalThis.window = win;
  globalThis.document = document;
  globalThis.localStorage = makeStorage();
  globalThis.sessionStorage = makeStorage();
  globalThis.navigator = { language: 'ko-KR', userAgent: 'stub' };
  globalThis.location = win.location;
  globalThis.fetch = function (url) {
    fetches.push(String(url));
    if (!win.__fetchHandler) return fakeChain();
    return win.__fetchHandler(String(url));
  };
  globalThis.alert = function () {};
  globalThis.confirm = function () { return true; };
  globalThis.setTimeout = function () { return 0; };
  globalThis.clearTimeout = function () {};
  globalThis.Intl = globalThis.Intl || {};
  globalThis.__El = El;
})();
