const btn = document.getElementById('btnTheme');
if (btn) {
    const applyTheme = (t) => { 
        document.body.setAttribute('data-theme', t); 
        btn.innerText = t === 'dark' ? '☀️' : '🌙'; 
    };
    if(localStorage.getItem('theme')) applyTheme(localStorage.getItem('theme'));
    btn.onclick = () => { 
        const t = document.body.getAttribute('data-theme') === 'dark' ? 'light' : 'dark'; 
        applyTheme(t); 
        localStorage.setItem('theme', t); 
    };
}