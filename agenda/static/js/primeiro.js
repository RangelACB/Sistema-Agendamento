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
  document.querySelectorAll('[data-print]').forEach(function(button) {
    button.addEventListener('click', function() {
      window.print();
    });
  });
});

document.addEventListener('DOMContentLoaded', function() {
  const radios = document.querySelectorAll('input[name="documento"]');
  const img = document.getElementById('imagemDocumento');
  const formContainer = document.querySelector('.agenda')?.closest('.container');

  radios.forEach(radio => {
    radio.addEventListener('change', () => {
      if (!img) return;
      if (radio.value === 'cni') {
        img.src = '/static/midias/cni.jpeg';
        img.alt = 'Exemplo de documento de identidade';
      } else if (radio.value === 'te') {
        img.src = '/static/midias/te2.jpeg';
        img.alt = 'Exemplo de título eleitoral';
      }
      img.hidden = false;
      if (formContainer) {
        formContainer.classList.add('has-document-preview');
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
  contrastButton.textContent = '◐';
  contrastButton.title = 'Alto contraste';
  contrastButton.setAttribute('aria-label', 'Ativar alto contraste');
  contrastButton.setAttribute('aria-pressed', String(savedContrast));

  const resetButton = document.createElement('button');
  resetButton.type = 'button';
  resetButton.textContent = '↺';
  resetButton.title = 'Redefinir opções';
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

document.addEventListener('DOMContentLoaded', function() {
  const dialog = document.createElement('dialog');
  dialog.className = 'confirm-dialog';
  dialog.setAttribute('aria-labelledby', 'confirm-dialog-title');
  dialog.innerHTML = `
    <h2 id="confirm-dialog-title">Confirmar exclusão</h2>
    <p>Deseja excluir permanentemente este registro?</p>
    <div class="dialog-actions">
      <button type="button" class="btn btn-secondary" data-dialog-cancel>Cancelar</button>
      <button type="button" class="btn btn-danger" data-dialog-confirm>Excluir</button>
    </div>
  `;
  document.body.appendChild(dialog);

  let pendingForm = null;

  document.querySelectorAll('form.confirm-delete').forEach(function(form) {
    form.addEventListener('submit', function(event) {
      event.preventDefault();
      pendingForm = form;
      if (typeof dialog.showModal === 'function') {
        dialog.showModal();
      } else if (window.confirm('Deseja excluir este registro?')) {
        form.submit();
      }
    });
  });

  dialog.querySelector('[data-dialog-cancel]').addEventListener('click', function() {
    pendingForm = null;
    dialog.close();
  });

  dialog.querySelector('[data-dialog-confirm]').addEventListener('click', function() {
    if (pendingForm) {
      pendingForm.submit();
    }
    dialog.close();
  });

  document.querySelectorAll('form').forEach(function(form) {
    form.addEventListener('submit', function() {
      form.querySelectorAll('button[type="submit"], input[type="submit"]').forEach(function(button) {
        button.disabled = true;
        button.setAttribute('aria-busy', 'true');
      });
    });
  });

  const progressSteps = document.querySelectorAll('.progress-step');
  if (progressSteps.length) {
    const radios = document.querySelectorAll('.agenda input[type="radio"]');
    const textFields = document.querySelectorAll('.agenda input:not([type="radio"]):not([type="hidden"])');

    function updateProgress() {
      const firstComplete = Array.from(radios).some(function(radio) { return radio.checked; });
      const dataComplete = Array.from(textFields).every(function(field) { return field.value.trim(); });

      progressSteps.forEach(function(step) { step.classList.remove('is-active', 'is-complete'); });

      if (dataComplete) {
        progressSteps.forEach(function(step) { step.classList.add('is-complete'); });
      } else if (firstComplete) {
        progressSteps[0].classList.add('is-complete');
        progressSteps[1].classList.add('is-active');
      } else {
        progressSteps[0].classList.add('is-active');
      }
    }

    radios.forEach(function(radio) { radio.addEventListener('change', updateProgress); });
    textFields.forEach(function(field) { field.addEventListener('input', updateProgress); });
  }
});

document.addEventListener('DOMContentLoaded', function() {
  const dateInputs = document.querySelectorAll('input[type="date"][name="dataagendamento"]');
  if (!dateInputs.length) return;

  fetch('/datas-indisponiveis')
    .then(function(response) { return response.ok ? response.json() : Promise.reject(); })
    .then(function(payload) {
      const indisponiveis = new Map(
        (payload.datas || []).map(function(item) { return [item.data, item.motivo]; })
      );

      dateInputs.forEach(function(input) {
        const today = new Date();
        const localToday = [
          today.getFullYear(),
          String(today.getMonth() + 1).padStart(2, '0'),
          String(today.getDate()).padStart(2, '0'),
        ].join('-');
        input.min = localToday;

        input.addEventListener('change', function() {
          if (!input.value) return;

          const data = new Date(input.value + 'T12:00:00');
          let motivo = indisponiveis.get(input.value);
          if (!motivo && data.getDay() === 0) motivo = 'domingo';
          if (!motivo && data.getDay() === 6) motivo = 'sábado';

          if (motivo) {
            input.setCustomValidity('Não é permitido agendar em ' + motivo + '. Escolha um dia útil.');
            input.reportValidity();
          } else {
            input.setCustomValidity('');
          }
        });

        input.form && input.form.addEventListener('submit', function(event) {
          if (!input.value) return;
          input.dispatchEvent(new Event('change'));
          if (!input.checkValidity()) event.preventDefault();
        });
      });
    })
    .catch(function() {
      dateInputs.forEach(function(input) {
        input.addEventListener('change', function() {
          const data = new Date(input.value + 'T12:00:00');
          if (data.getDay() === 0 || data.getDay() === 6) {
            input.setCustomValidity('Não é permitido agendar em fins de semana.');
          } else {
            input.setCustomValidity('');
          }
        });
      });
    });
});

