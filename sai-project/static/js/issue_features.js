document.querySelectorAll('[data-label-color]').forEach((label) => {
    const color = label.dataset.labelColor;
    if (!/^#[0-9a-f]{6}$/i.test(color || '')) return;

    const red = parseInt(color.slice(1, 3), 16);
    const green = parseInt(color.slice(3, 5), 16);
    const blue = parseInt(color.slice(5, 7), 16);
    const luminance = (0.299 * red + 0.587 * green + 0.114 * blue) / 255;
    label.style.backgroundColor = color;
    label.style.borderColor = color;
    label.style.color = luminance > 0.58 ? '#111827' : '#FFFFFF';
});
