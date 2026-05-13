import '@testing-library/jest-dom';

// jsdom nie implementuje scrollIntoView — mockujemy globalnie.
Element.prototype.scrollIntoView = () => {};
