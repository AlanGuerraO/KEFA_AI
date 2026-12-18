import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import PageHeader from '../components/PageHeader';
import Icon from '../components/Icon';
import { useAuth } from '../context/AuthContext';
import {
  getGoogleStatus,
  connectGoogle,
  unlinkGoogle,
  getTelegramStatus,
  generateTelegramLinkToken,
  unlinkTelegram,
} from '../services/api';

const services = [
  {
    name: 'Google Calendar',
    icon: 'calendar',
    subtitle: 'Tu tiempo, organizado',
    description: 'Agenda reuniones, clases y actividades.',
    url: 'https://calendar.google.com/',
    action: 'Abrir calendario',
    instruction: 'Agenda una reunión de equipo mañana a las 5 de la tarde durante una hora.',
  },
  {
    name: 'Google Tasks',
    icon: 'tasks',
    subtitle: 'Tus pendientes bajo control',
    description: 'Crea y organiza tus tareas personales.',
    url: 'https://tasks.google.com/',
    action: 'Abrir tareas',
    instruction: 'Crea una tarea llamada Preparar mi presentación.',
  },
  {
    name: 'Gmail',
    icon: 'message',
    subtitle: 'Tu correo electrónico',
    description: 'Consulta y busca correos con KEFA.',
    url: 'https://mail.google.com/',
    action: 'Abrir Gmail',
    instruction: 'Muéstrame mis correos recientes.',
  },
];

export default function Integrations() {
  const { requestWithAuth } = useAuth();
  const [google, setGoogle] = useState(null);
  const [telegram, setTelegram] = useState(null);
  const [linkCode, setLinkCode] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function refreshStatus() {
    const results = await Promise.allSettled([
      requestWithAuth(getGoogleStatus),
      requestWithAuth(getTelegramStatus),
    ]);

    setGoogle(results[0].status === 'fulfilled'
      ? results[0].value : null);

    setTelegram(results[1].status === 'fulfilled'
      ? results[1].value : null);

    if (results[1].status === 'fulfilled'
        && results[1].value.linked) {
      setLinkCode(null);
    }

    if (results.some(result => result.status === 'rejected')) {
      throw new Error('No se pudo consultar el estado de todas las integraciones.');
    }
  }

  async function run(action) {
    setBusy(true);
    setError('');
    try {
      await action();
    } catch (err) {
      setError(err.message || 'No se pudo completar la solicitud.');
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    run(refreshStatus);
  }, []);

  function handleConnectGoogle() {
    run(async () => {
      const result = await requestWithAuth(connectGoogle);
      if (!result?.authorization_url) {
        throw new Error('No se recibió la URL de autorización.');
      }
      window.location.assign(result.authorization_url);
    });
  }

  function handleUnlinkGoogle() {
    if (!window.confirm('¿Desvincular tu cuenta de Google?')) return;

    run(async () => {
      await requestWithAuth(unlinkGoogle);
      await refreshStatus();
    });
  }

  function handleLinkTelegram() {
    run(async () => {
      setLinkCode(null);
      const result = await requestWithAuth(generateTelegramLinkToken);
      setLinkCode(result);
    });
  }

  function handleUnlinkTelegram() {
    if (!window.confirm('¿Desvincular tu cuenta de Telegram?')) return;

    run(async () => {
      await requestWithAuth(unlinkTelegram);
      setLinkCode(null);
      await refreshStatus();
    });
  }

  function connectionLabel(account) {
    if (account === null) return 'Estado sin confirmar';
    return account.linked ? 'Cuenta vinculada' : 'Sin vincular';
  }

  return (
    <>
      <PageHeader
        eyebrow="TUS HERRAMIENTAS"
        title="Integraciones"
        description="Conecta tus cuentas personales con KEFA AI."
        actions={
          <Link to="/conversaciones" className="btn btn-primary">
            Hablar con KEFA <Icon name="arrow" size={17}/>
          </Link>
        }
      />

      <section className="kefa-integration-hero">
        <div>
          <span className="kefa-integration-kicker">
            <Icon name="sparkles" size={16}/>
            ORGANIZA SIN CAMBIAR DE APP
          </span>
          <h2>Lo que necesitas, conectado a tu día.</h2>
          <p>Administra las conexiones de tu propia cuenta.</p>
        </div>
        <span className="kefa-integration-illustration">
          <Icon name="plug" size={42}/>
        </span>
      </section>

      {error && <p className="field-error" role="alert">{error}</p>}

      <section className="card kefa-other-integrations">
        <div className="settings-title">
          <span className="icon-square">
            <Icon name="shield"/>
          </span>
          <div>
            <h2>Cuenta de Google</h2>
            <p>{connectionLabel(google)}</p>
            {google?.linked && <p>{google.email}</p>}
          </div>
        </div>

        <div className="kefa-integration-actions">
          {google?.linked ? (
            <button
              className="btn btn-secondary"
              disabled={busy}
              onClick={handleUnlinkGoogle}>
              Desvincular Google
            </button>
          ) : (
            <button
              className="btn btn-primary"
              disabled={busy || google === null}
              onClick={handleConnectGoogle}>
              Conectar Google
            </button>
          )}

          <button
            className="btn btn-secondary"
            disabled={busy}
            onClick={() => run(refreshStatus)}>
            Actualizar estado
          </button>
        </div>

        <p className="kefa-integration-footnote">
          Después de autorizar Google, regresa a esta pantalla
          y presiona Actualizar estado.
        </p>
      </section>

      <div className="integration-grid kefa-integration-grid">
        {services.map(service => (
          <article
            className="card kefa-integration-card"
            key={service.name}>

            <div className="kefa-integration-top">
              <span className="integration-icon">
                <Icon name={service.icon} size={27}/>
              </span>
              <span className="mini-tag">
                {connectionLabel(google)}
              </span>
            </div>

            <p className="integration-type">{service.subtitle}</p>
            <h2>{service.name}</h2>
            <p>{service.description}</p>

            <div className="kefa-integration-actions">
              {google?.linked && (
                <Link
                  className="btn btn-primary"
                  to="/conversaciones"
                  state={{ example: service.instruction }}>
                  Pedirle a KEFA
                  <Icon name="arrow" size={16}/>
                </Link>
              )}

              <a
                className="btn btn-secondary"
                target="_blank"
                rel="noreferrer"
                href={service.url}>
                {service.action}
                <Icon name="external" size={15}/>
              </a>
            </div>
          </article>
        ))}

        <article className="card kefa-integration-card">
          <div className="kefa-integration-top">
            <span className="integration-icon">
              <Icon name="telegram" size={27}/>
            </span>
            <span className="mini-tag">
              {connectionLabel(telegram)}
            </span>
          </div>

          <p className="integration-type">Tu asistente móvil</p>
          <h2>Telegram</h2>
          <p>Envía instrucciones a KEFA desde el bot.</p>

          {telegram?.linked && telegram.telegram_username && (
            <p>@{telegram.telegram_username}</p>
          )}

          <div className="kefa-integration-actions">
            {telegram?.linked ? (
              <button
                className="btn btn-secondary"
                disabled={busy}
                onClick={handleUnlinkTelegram}>
                Desvincular Telegram
              </button>
            ) : (
              <button
                className="btn btn-primary"
                disabled={busy || telegram === null}
                onClick={handleLinkTelegram}>
                Generar código
              </button>
            )}

            <button
              className="btn btn-secondary"
              disabled={busy}
              onClick={() => run(refreshStatus)}>
              Actualizar estado
            </button>
          </div>

          {linkCode && !telegram?.linked && (
            <div>
              <p>Envía este comando al bot oficial de KEFA AI:</p>
              <p style={{ overflowWrap: 'anywhere' }}>
                <code>/start {linkCode.token}</code>
              </p>
              <p>
                Vence: {new Date(linkCode.expires_at).toLocaleString()}
              </p>
              <p>No compartas este código con otras personas.</p>
            </div>
          )}
        </article>
      </div>

      <p className="kefa-integration-footnote">
        <Icon name="info" size={16}/>
        Las conexiones pertenecen a tu usuario.
        Las operaciones dependen de los permisos autorizados.
      </p>
    </>
  );
}
