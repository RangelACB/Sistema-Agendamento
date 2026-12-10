// static/js/mensagem.js

window.addEventListener('DOMContentLoaded', () => {
    // Seleciona todas as mensagens que tenham id começando com "mensagem"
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
      if (radio.value === 'cni') {
        img.src = '/static/midias/cni.jpeg';
        img.style.display = 'block';
      } else if (radio.value === 'te') {
        img.src = '/static/midias/te2.jpeg';
        img.style.display = 'block';
      }
    });
  });
});

