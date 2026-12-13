/* InvenData · comportamiento de la interfaz.
 *
 * Solo mejora lo que ya funciona sin JavaScript: menús, hojas, buscador rápido, avisos,
 * cifras animadas y apariciones suaves. Nada de esto guarda datos ni cambia permisos.
 */
(function () {
  "use strict";

  var movimientoReducido = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var app = document.getElementById("app");
  var abiertos = []; // capas abiertas, la última arriba: se cierran con Escape en orden

  function cerrarUltima() {
    var capa = abiertos.pop();
    if (capa) { capa.cerrar(); }
  }

  function bloquearScroll(si) {
    document.body.classList.toggle("menu-abierto", si);
  }

  /* ---------- Menú: grupos desplegables en escritorio, hoja en el celular ---------- */

  var botonesMenu = document.querySelectorAll("[data-abrir-menu]");
  function abrirMenu(si) {
    if (!app) { return; }
    app.classList.toggle("menu-abierto", si);
    bloquearScroll(si);
    botonesMenu.forEach(function (b) { b.setAttribute("aria-expanded", si ? "true" : "false"); });
    if (si) {
      abiertos.push({ menu: true, cerrar: function () { abrirMenu(false); } });
    } else {
      abiertos = abiertos.filter(function (c) { return !c.menu; });
    }
  }
  botonesMenu.forEach(function (b) {
    b.addEventListener("click", function () { abrirMenu(true); });
  });
  document.querySelectorAll("[data-cerrar-menu]").forEach(function (el) {
    el.addEventListener("click", function () { abrirMenu(false); });
  });
  window.matchMedia("(min-width: 1024px)").addEventListener("change", function () {
    abrirMenu(false);
  });

  // Grupos del menú de escritorio: uno solo abierto a la vez. Se abren al pasar el mouse
  // (con un pequeño margen para cruzar hasta el panel) o con clic y teclado.
  var grupos = Array.prototype.slice.call(document.querySelectorAll(".menu__grupo"));
  var escritorio = window.matchMedia("(min-width: 1024px)");
  var conMouse = window.matchMedia("(hover: hover) and (pointer: fine)");
  var temporizador = null;

  function abrirGrupo(grupo) {
    clearTimeout(temporizador);
    grupos.forEach(function (g) {
      var abrir = g === grupo;
      g.classList.toggle("menu__grupo--abierto", abrir);
      var d = g.querySelector("[data-grupo]");
      if (d) { d.setAttribute("aria-expanded", abrir ? "true" : "false"); }
    });
  }
  function cerrarGrupos() { abrirGrupo(null); }

  grupos.forEach(function (grupo) {
    var disparador = grupo.querySelector("[data-grupo]");
    if (!disparador) { return; }
    disparador.addEventListener("click", function () {
      if (!escritorio.matches) { return; }
      var abierto = grupo.classList.contains("menu__grupo--abierto");
      abrirGrupo(abierto ? null : grupo);
    });
    grupo.addEventListener("mouseenter", function () {
      if (escritorio.matches && conMouse.matches) { abrirGrupo(grupo); }
    });
    grupo.addEventListener("mouseleave", function () {
      if (!escritorio.matches || !conMouse.matches) { return; }
      clearTimeout(temporizador);
      temporizador = setTimeout(function () {
        if (grupo.contains(document.activeElement)) { return; }
        grupo.classList.remove("menu__grupo--abierto");
        disparador.setAttribute("aria-expanded", "false");
      }, 160);
    });
    grupo.addEventListener("focusout", function (e) {
      if (!grupo.contains(e.relatedTarget)) {
        grupo.classList.remove("menu__grupo--abierto");
        disparador.setAttribute("aria-expanded", "false");
      }
    });
  });
  document.addEventListener("click", function (e) {
    if (!e.target.closest(".menu__grupo")) { cerrarGrupos(); }
  });

  /* ---------- Hojas (Registrar) ---------- */

  function abrirHoja(hoja) {
    hoja.hidden = false;
    bloquearScroll(true);
    var primero = hoja.querySelector("a, button:not(.hoja__velo)");
    if (primero) { primero.focus({ preventScroll: true }); }
    abiertos.push({
      cerrar: function () {
        hoja.hidden = true;
        bloquearScroll(false);
      }
    });
  }
  document.querySelectorAll("[data-abrir-hoja]").forEach(function (b) {
    b.addEventListener("click", function () {
      var hoja = document.getElementById(b.getAttribute("data-abrir-hoja"));
      if (hoja) { abrirHoja(hoja); }
    });
  });
  document.querySelectorAll("[data-cerrar-hoja]").forEach(function (b) {
    b.addEventListener("click", cerrarUltima);
  });

  /* ---------- Buscador rápido (Ctrl K) ---------- */

  var buscador = document.getElementById("buscador");
  var campo = document.querySelector("[data-buscador-campo]");
  var enlaces = Array.prototype.slice.call(document.querySelectorAll("[data-buscador-lista] a"));
  var vacio = document.querySelector("[data-buscador-vacio]");
  var marcado = 0;

  function normalizar(texto) {
    return texto.toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "");
  }
  function visibles() {
    return enlaces.filter(function (a) { return !a.parentNode.hidden; });
  }
  function marcar(indice) {
    var lista = visibles();
    lista.forEach(function (a) { a.classList.remove("seleccionado"); });
    if (!lista.length) { return; }
    marcado = (indice + lista.length) % lista.length;
    lista[marcado].classList.add("seleccionado");
    lista[marcado].scrollIntoView({ block: "nearest" });
  }
  function filtrar() {
    var q = normalizar(campo.value.trim());
    var vistos = {};
    enlaces.forEach(function (a) {
      var clave = a.getAttribute("href") + a.textContent;
      var coincide = !q || normalizar(a.getAttribute("data-texto")).indexOf(q) !== -1;
      a.parentNode.hidden = !coincide || vistos[clave];
      vistos[clave] = true;
    });
    if (vacio) { vacio.hidden = visibles().length > 0; }
    marcar(0);
  }
  function abrirBuscador() {
    if (!buscador || !buscador.hidden) { return; }
    buscador.hidden = false;
    campo.value = "";
    filtrar();
    campo.focus();
    abiertos.push({ cerrar: function () { buscador.hidden = true; } });
  }
  if (buscador && campo) {
    document.querySelectorAll("[data-abrir-buscador]").forEach(function (b) {
      b.addEventListener("click", abrirBuscador);
    });
    document.querySelectorAll("[data-cerrar-buscador]").forEach(function (b) {
      b.addEventListener("click", cerrarUltima);
    });
    campo.addEventListener("input", filtrar);
    campo.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown") { e.preventDefault(); marcar(marcado + 1); }
      if (e.key === "ArrowUp") { e.preventDefault(); marcar(marcado - 1); }
      if (e.key === "Enter") {
        var elegido = visibles()[marcado];
        if (elegido) { e.preventDefault(); window.location.href = elegido.href; }
      }
    });
  }

  document.addEventListener("keydown", function (e) {
    var tecla = e.key || "";
    var escribiendo = /input|textarea|select/i.test((e.target.tagName || "")) || e.target.isContentEditable;
    if ((e.ctrlKey || e.metaKey) && tecla.toLowerCase() === "k") {
      e.preventDefault();
      abrirBuscador();
    } else if (tecla === "/" && !escribiendo) {
      e.preventDefault();
      abrirBuscador();
    } else if (tecla === "Escape") {
      if (abiertos.length) { cerrarUltima(); } else { cerrarGrupos(); }
    }
  });

  /* ---------- Confirmación de acciones delicadas (desactivar, activar…) ---------- */

  var dialogo = document.getElementById("confirmacion");
  if (dialogo) {
    var textoDialogo = dialogo.querySelector("[data-confirmacion-texto]");
    var aceptar = dialogo.querySelector("[data-aceptar-confirmacion]");
    var pendiente = null;
    var cerrarDialogo = function () {
      dialogo.hidden = true;
      bloquearScroll(false);
      pendiente = null;
    };
    document.addEventListener("submit", function (e) {
      var form = e.target;
      if (!form.hasAttribute || !form.hasAttribute("data-confirmar-accion")) { return; }
      if (form.dataset.confirmado === "si") { return; }
      e.preventDefault();
      pendiente = form;
      textoDialogo.textContent = form.getAttribute("data-confirmar-accion");
      var peligro = form.hasAttribute("data-peligro");
      aceptar.classList.toggle("boton--peligro-lleno", peligro);
      aceptar.textContent = peligro ? "Sí, desactivar" : "Confirmar";
      dialogo.hidden = false;
      bloquearScroll(true);
      aceptar.focus();
      abiertos.push({ cerrar: cerrarDialogo });
    });
    aceptar.addEventListener("click", function () {
      if (!pendiente) { return; }
      var form = pendiente;
      form.dataset.confirmado = "si";
      abiertos.pop();
      cerrarDialogo();
      if (form.requestSubmit) { form.requestSubmit(); } else { form.submit(); }
    });
    dialogo.querySelectorAll("[data-cerrar-confirmacion]").forEach(function (b) {
      b.addEventListener("click", function () { abiertos.pop(); cerrarDialogo(); });
    });
  }

  /* ---------- Menú de usuario ---------- */

  var menuUsuario = document.querySelector(".usuario-menu");
  if (menuUsuario) {
    document.addEventListener("click", function (e) {
      if (!menuUsuario.contains(e.target)) { menuUsuario.removeAttribute("open"); }
    });
  }

  /* ---------- Avisos ---------- */

  document.querySelectorAll(".alerta").forEach(function (aviso) {
    function quitar() {
      aviso.classList.add("alerta--saliendo");
      setTimeout(function () { aviso.remove(); }, 300);
    }
    var cerrar = aviso.querySelector(".alerta__cerrar");
    if (cerrar) { cerrar.addEventListener("click", quitar); }
    if (aviso.classList.contains("alerta-success")) { setTimeout(quitar, 6000); }
  });

  /* ---------- Barra superior con sombra al bajar ---------- */

  var barra = document.getElementById("barra-sup");
  if (barra) {
    var sombra = function () { barra.classList.toggle("con-sombra", window.scrollY > 4); };
    window.addEventListener("scroll", sombra, { passive: true });
    sombra();
  }

  /* ---------- Onda al tocar un botón ---------- */

  if (!movimientoReducido) {
    document.addEventListener("pointerdown", function (e) {
      var boton = e.target.closest(".boton");
      if (!boton || boton.disabled) { return; }
      var caja = boton.getBoundingClientRect();
      var onda = document.createElement("span");
      onda.className = "onda-boton";
      onda.style.left = e.clientX - caja.left + "px";
      onda.style.top = e.clientY - caja.top + "px";
      boton.appendChild(onda);
      setTimeout(function () { onda.remove(); }, 650);
    });
  }

  /* ---------- Cifras que cuentan hasta su valor ---------- */

  var formato = function (valor, decimales) {
    return valor.toLocaleString("es-CO", {
      minimumFractionDigits: decimales,
      maximumFractionDigits: decimales
    });
  };
  function contar(el) {
    var fin = parseFloat(el.getAttribute("data-contar"));
    var decimales = parseInt(el.getAttribute("data-decimales") || "0", 10);
    if (isNaN(fin) || movimientoReducido) { return; }
    var nodo = el.firstChild && el.firstChild.nodeType === 3 ? el.firstChild : null;
    if (!nodo) { return; }
    var inicio = null;
    var duracion = 900;
    function paso(t) {
      if (inicio === null) { inicio = t; }
      var avance = Math.min((t - inicio) / duracion, 1);
      var suave = 1 - Math.pow(1 - avance, 3);
      nodo.nodeValue = formato(fin * suave, decimales) + " ";
      if (avance < 1) { requestAnimationFrame(paso); } else { nodo.nodeValue = formato(fin, decimales) + " "; }
    }
    requestAnimationFrame(paso);
  }

  /* ---------- Las cifras cuentan cuando entran a la vista ---------- */
  // El contenido siempre está visible: solo el número se anima, desde su valor final escrito.

  if ("IntersectionObserver" in window && !movimientoReducido) {
    var observador = new IntersectionObserver(function (entradas) {
      entradas.forEach(function (entrada) {
        if (entrada.isIntersecting) {
          contar(entrada.target);
          observador.unobserve(entrada.target);
        }
      });
    });
    document.querySelectorAll("[data-contar]").forEach(function (el) { observador.observe(el); });
  }

  /* ---------- Inicio: la cadena del día filtra los pendientes ---------- */

  var etapas = document.querySelectorAll("[data-etapa]");
  if (etapas.length) {
    var filas = document.querySelectorAll("[data-de-etapa]");
    var quitarFiltro = document.querySelector("[data-quitar-filtro]");
    var sinPendientes = document.querySelector("[data-sin-pendientes]");
    var aplicar = function (etapa) {
      var hay = 0;
      etapas.forEach(function (b) {
        b.setAttribute("aria-pressed", b.getAttribute("data-etapa") === etapa ? "true" : "false");
      });
      filas.forEach(function (fila) {
        var mostrar = !etapa || fila.getAttribute("data-de-etapa") === etapa;
        fila.hidden = !mostrar;
        if (mostrar) { hay += 1; }
      });
      if (quitarFiltro) { quitarFiltro.hidden = !etapa; }
      if (sinPendientes) { sinPendientes.hidden = hay > 0; }
    };
    etapas.forEach(function (b) {
      b.addEventListener("click", function () {
        var activa = b.getAttribute("aria-pressed") === "true";
        aplicar(activa ? null : b.getAttribute("data-etapa"));
      });
    });
    if (quitarFiltro) { quitarFiltro.addEventListener("click", function () { aplicar(null); }); }
  }

  /* ---------- Ingreso: ver la contraseña e indicar que está entrando ---------- */

  document.querySelectorAll("[data-ver-clave]").forEach(function (boton) {
    var entrada = document.getElementById(boton.getAttribute("data-ver-clave"));
    if (!entrada) { return; }
    boton.hidden = false;
    boton.addEventListener("click", function () {
      var ver = entrada.type === "password";
      entrada.type = ver ? "text" : "password";
      boton.textContent = ver ? "Ocultar" : "Mostrar";
      boton.setAttribute("aria-pressed", ver ? "true" : "false");
    });
  });
  document.querySelectorAll("form[data-enviando]").forEach(function (form) {
    form.addEventListener("submit", function () {
      var boton = form.querySelector("[type=submit]");
      if (!boton) { return; }
      boton.setAttribute("aria-busy", "true");
      boton.innerHTML = '<svg class="icono girando" viewBox="0 0 24 24" aria-hidden="true">' +
        '<path d="M12 3a9 9 0 1 1-9 9"/></svg>' + form.getAttribute("data-enviando");
    });
  });

  /* ---------- Conteo: la cantidad se escribe en la unidad del producto ---------- */
  // Cada opción trae data-unidad (KG o PAQUETE) y data-simbolo. Al elegir el producto,
  // la etiqueta dice «Cantidad (kg)» o «Cantidad (paquetes)», el campo acepta enteros si son
  // paquetes y se ocultan el embultado y los bultos, que no aplican a lo que va por paquete.
  // El servidor valida siempre: esto solo evita errores a quien cuenta.

  document.querySelectorAll("form[data-conteo-unidad]").forEach(function (form) {
    // data-conteo-unidad puede nombrar el campo de cantidad; por defecto, «cantidad».
    var nombre = form.getAttribute("data-conteo-unidad") || "cantidad";
    var producto = form.elements.namedItem("producto");
    var cantidad = form.elements.namedItem(nombre);
    var caja = form.querySelector('[data-campo="' + nombre + '"]');
    if (!producto || !cantidad || !caja) { return; }
    var etiqueta = caja.querySelector("[data-etiqueta]");
    var ayuda = caja.querySelector("[data-ayuda]");
    var soloPesables = ["estado_lote_resultante", "cantidad_bultos"].map(function (nombre) {
      return form.querySelector('[data-campo="' + nombre + '"]');
    }).filter(Boolean);

    function actualizar() {
      var opcion = producto.options[producto.selectedIndex];
      var unidad = opcion ? opcion.getAttribute("data-unidad") : null;
      var base = etiqueta.getAttribute("data-base") || "Cantidad";
      if (!unidad) {
        etiqueta.textContent = base;
        if (ayuda) { ayuda.hidden = false; }
        soloPesables.forEach(function (c) { c.hidden = false; });
        return;
      }
      var paquete = unidad === "PAQUETE";
      etiqueta.textContent = base + " (" + opcion.getAttribute("data-simbolo") + ")";
      if (ayuda) { ayuda.hidden = true; }
      cantidad.step = paquete ? "1" : "0.01";
      cantidad.min = paquete ? "1" : "0.01";
      cantidad.inputMode = paquete ? "numeric" : "decimal";
      soloPesables.forEach(function (c) { c.hidden = paquete; });
    }

    producto.addEventListener("change", actualizar);
    actualizar();
  });

  /* ---------- Tablas de formulario: agregar filas (formsets) ---------- */
  // Las filas fijas no siempre alcanzan. El botón copia el molde (empty_form de Django),
  // cambia __prefix__ por el siguiente índice y sube TOTAL_FORMS, sin perder lo escrito.
  // El tope es el max_num del formset; el servidor valida igual cada fila.

  document.querySelectorAll("[data-agregar-fila]").forEach(function (caja) {
    var prefijo = caja.getAttribute("data-agregar-fila");
    var form = caja.closest("form");
    var total = form && form.elements.namedItem(prefijo + "-TOTAL_FORMS");
    var molde = form && form.querySelector('template[data-molde="' + prefijo + '"]');
    var cuerpo = form && form.querySelector('[data-filas="' + prefijo + '"] tbody');
    if (!total || !molde || !cuerpo) { return; }
    var maximo = parseInt(caja.getAttribute("data-max"), 10) || 1000;
    var boton = caja.querySelector("button");
    var aviso = caja.querySelector("[data-agregar-aviso]");

    function revisar() {
      var lleno = parseInt(total.value, 10) >= maximo;
      boton.disabled = lleno;
      aviso.textContent = lleno ? "Llegó al máximo de " + maximo + " filas." : "";
    }

    boton.addEventListener("click", function () {
      var indice = parseInt(total.value, 10);
      if (indice >= maximo) { return; }
      cuerpo.insertAdjacentHTML("beforeend", molde.innerHTML.replace(/__prefix__/g, String(indice)));
      total.value = indice + 1;
      var primero = cuerpo.lastElementChild && cuerpo.lastElementChild.querySelector("select, input");
      if (primero) { primero.focus(); }
      revisar();
    });

    caja.hidden = false;
    revisar();
  });
  // Paginación en el navegador de las tablas que llegan completas a la página (secciones de
  // los reportes, detalles de un documento): POR_PAGINA filas, como los listados del
  // servidor. La fila de totales (data-fija) queda siempre visible. No se paginan las tablas
  // de un formulario, porque sus filas son campos que se envían.
  var POR_PAGINA = 10;
  document.querySelectorAll(".tabla-caja > table.tabla").forEach(function (tabla) {
    if (tabla.closest("form") || tabla.hasAttribute("data-sin-paginar")) { return; }
    var cuerpo = tabla.tBodies[0];
    if (!cuerpo) { return; }
    var filas = Array.prototype.filter.call(cuerpo.rows, function (fila) {
      return !fila.hasAttribute("data-fija") && !fila.querySelector(".tabla__vacia");
    });
    var porPagina = parseInt(tabla.getAttribute("data-por-pagina"), 10) || POR_PAGINA;
    if (filas.length <= porPagina) { return; }
    var paginas = Math.ceil(filas.length / porPagina);
    var caja = tabla.parentElement;
    var nav = document.createElement("nav");
    nav.className = "paginacion";
    nav.setAttribute("aria-label", "Paginación de la tabla");
    nav.innerHTML =
      '<span aria-live="polite"></span><span class="paginacion__botones">' +
      '<button class="boton boton--claro boton--chico" type="button">Anterior</button>' +
      '<button class="boton boton--claro boton--chico" type="button">Siguiente</button></span>';
    var texto = nav.firstElementChild;
    var botones = nav.querySelectorAll("button");
    var actual = 1;

    function mostrar(pagina, desplazar) {
      actual = Math.min(Math.max(pagina, 1), paginas);
      var desde = (actual - 1) * porPagina;
      filas.forEach(function (fila, i) {
        fila.classList.toggle("fila-oculta", i < desde || i >= desde + porPagina);
      });
      texto.textContent = "Página " + actual + " de " + paginas + " · " + filas.length + " registros";
      botones[0].hidden = actual === 1;
      botones[1].hidden = actual === paginas;
      caja.scrollLeft = 0;
      if (desplazar && caja.getBoundingClientRect().top < 0) {
        caja.scrollIntoView({ block: "start" });
      }
    }

    botones[0].addEventListener("click", function () { mostrar(actual - 1, true); });
    botones[1].addEventListener("click", function () { mostrar(actual + 1, true); });
    caja.insertAdjacentElement("afterend", nav);
    mostrar(1, false);
  });
})();
