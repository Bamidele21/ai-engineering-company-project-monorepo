require("@testing-library/jest-dom");

if (typeof window !== "undefined") {
  if (!window.matchMedia) {
    window.matchMedia = (query) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener() {},
      removeListener() {},
      addEventListener() {},
      removeEventListener() {},
      dispatchEvent() {
        return false;
      },
    });
  }

  if (!global.ResizeObserver) {
    global.ResizeObserver = class ResizeObserver {
      observe() {}
      unobserve() {}
      disconnect() {}
    };
  }

  if (typeof Element.prototype.scrollTo !== "function") {
    Element.prototype.scrollTo = function scrollTo() {};
  }

  if (!global.requestAnimationFrame) {
    global.requestAnimationFrame = (callback) =>
      setTimeout(() => callback(Date.now()), 16);
    global.cancelAnimationFrame = (id) => clearTimeout(id);
  }
}
