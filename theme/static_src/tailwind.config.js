// theme/static_src/tailwind.config.js
module.exports = {
    content: [
        /* Theme app templates */
        '../templates/**/*.html',
        
        /* Project main templates directory */
        '../../templates/**/*.html',
        
        /* All Django apps templates */
        '../../**/templates/**/*.html',
        
        /* Optional: templatetags Python files (if they contain Tailwind classes as strings) */
        '../../apps/**/templatetags/**/*.py',
        "../../apps/**/templates/**/*.html",
    ],
    theme: {
        extend: {
            fontFamily: {
                sans: ['DM Sans', 'sans-serif','Inter', 'system-ui'],
                heading: ['Syne', 'sans-serif'],
            },
        },
    },
    plugins: [
        require('@tailwindcss/forms'),
        require('@tailwindcss/typography'),
        require('@tailwindcss/aspect-ratio'),
    ],
    colors: {
        primary: { DEFAULT: "#4f46e5", hover: "#4338ca" },
        surface:  "#f8fafc",
        sidebar:  "#0f172a",
        muted:    "#64748b",
        border:   "#e2e8f0",
        danger:   "#ef4444",
        success:  "#22c55e",
        warning:  "#f59e0b",
      }
};