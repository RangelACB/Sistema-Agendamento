// static/js/mensagem.js

window.addEventListener('DOMContentLoaded', () => {
    const mensagens = document.querySelectorAll('.msg2');

    mensagens.forEach(msg => {
        // Esconde cada mensagem após 5 segundos
        setTimeout(() => {
            msg.style.transition = 'opacity 0.5s';
            msg.style.opacity = '0';
            setTimeout(() => msg.remove(), 500);
        }, 5000);
    });
});

document.addEventListener('DOMContentLoaded', function() {
  const radios = document.querySelectorAll('input[name="documento"]');
  const img = document.getElementById('imagemDocumento');

  radios.forEach(radio => {
    radio.addEventListener('change', () => {
      if (!img) return;
      if (radio.value === 'cni') {
        img.src = '/static/midias/cni.jpeg';
        img.alt = 'Exemplo de documento de identidade';
        img.style.display = 'block';
      } else if (radio.value === 'te') {
        img.src = '/static/midias/te2.jpeg';
        img.alt = 'Exemplo de título eleitoral';
        img.style.display = 'block';
      }
    });
  });
});

document.addEventListener('DOMContentLoaded', function() {
  const root = document.documentElement;
  const savedText = localStorage.getItem('acessibilidade-texto') === 'grande';
  const savedContrast = localStorage.getItem('acessibilidade-contraste') === 'alto';

  root.classList.toggle('large-text', savedText);
  root.classList.toggle('high-contrast', savedContrast);

  const toolbar = document.createElement('aside');
  toolbar.className = 'accessibility-toolbar';
  toolbar.setAttribute('aria-label', 'Opções de acessibilidade');

  const textButton = document.createElement('button');
  textButton.type = 'button';
  textButton.textContent = 'A+';
  textButton.setAttribute('aria-label', 'Aumentar tamanho do texto');
  textButton.setAttribute('aria-pressed', String(savedText));

  const contrastButton = document.createElement('button');
  contrastButton.type = 'button';
  contrastButton.textContent = 'Contraste';
  contrastButton.setAttribute('aria-label', 'Ativar alto contraste');
  contrastButton.setAttribute('aria-pressed', String(savedContrast));

  const resetButton = document.createElement('button');
  resetButton.type = 'button';
  resetButton.textContent = 'Redefinir';
  resetButton.setAttribute('aria-label', 'Redefinir opções de acessibilidade');

  textButton.addEventListener('click', function() {
    const active = root.classList.toggle('large-text');
    textButton.setAttribute('aria-pressed', String(active));
    localStorage.setItem('acessibilidade-texto', active ? 'grande' : 'normal');
  });

  contrastButton.addEventListener('click', function() {
    const active = root.classList.toggle('high-contrast');
    contrastButton.setAttribute('aria-pressed', String(active));
    localStorage.setItem('acessibilidade-contraste', active ? 'alto' : 'normal');
  });

  resetButton.addEventListener('click', function() {
    root.classList.remove('large-text', 'high-contrast');
    textButton.setAttribute('aria-pressed', 'false');
    contrastButton.setAttribute('aria-pressed', 'false');
    localStorage.removeItem('acessibilidade-texto');
    localStorage.removeItem('acessibilidade-contraste');
  });

  toolbar.append(textButton, contrastButton, resetButton);
  document.body.appendChild(toolbar);
});

