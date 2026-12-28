import "@testing-library/jest-dom/vitest";

// jsdom has no layout. CodeMirror measures text with ranges, and the dialogs open as modals.
Range.prototype.getClientRects = () => [] as unknown as DOMRectList;
Range.prototype.getBoundingClientRect = () => new DOMRect();
HTMLDialogElement.prototype.showModal = function () { this.open = true; };
HTMLDialogElement.prototype.close = function () { this.open = false; };
