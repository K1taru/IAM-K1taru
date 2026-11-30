import { person } from '@content/profile'
import { PageMotion } from '@/components/page-motion'
import './contact.css'

const channels = [
  {
    label: 'LinkedIn',
    href: person.linkedin,
    action: 'Connect on LinkedIn',
    description: 'Start a conversation about a role, a collaboration, or a shared interest in engineering.',
  },
  {
    label: 'GitHub',
    href: person.github,
    action: 'Explore my GitHub',
    description: 'Take a closer look at my code, follow a project, or open an issue in its repository.',
  },
]

export function ContactPage() {
  return (
    <PageMotion>
      <div className="contact-page">
        <header className="page-intro contact-intro">
          <div>
            <p className="panel-label mb-4">Contact</p>
            <h1 className="page-title">Let’s build something useful.</h1>
            <p className="page-lede">
              Have a project, role, or technical question in mind? I’d love to hear
              about it. Let’s talk software, applied machine learning, or the point
              where hardware meets code.
            </p>
          </div>
        </header>

        <div className="contact-layout">
          <section className="panel-frame panel-pad contact-email" aria-labelledby="contact-email-title">
            <div>
              <p className="panel-label">Start a conversation</p>
              <h2 id="contact-email-title" className="contact-heading mt-3">A good idea starts with hello.</h2>
              <p className="mt-4 text-muted">For project details and opportunities, send me an email.</p>
            </div>
            <div className="contact-email-action">
              <p className="contact-address">{person.email}</p>
              <a className="button button-primary" href={`mailto:${person.email}`}>Write an email</a>
            </div>
            <dl className="contact-location">
              <div>
                <dt className="panel-label">Based in</dt>
                <dd>{person.location}</dd>
              </div>
              <div>
                <dt className="panel-label">Time zone</dt>
                <dd>Philippine Time · UTC+8</dd>
              </div>
            </dl>
          </section>

          <div className="contact-channels">
            {channels.map(({ label, href, action, description }) => (
              <a key={label} href={href} className="panel-frame panel-pad contact-channel">
                <p className="panel-label">{label}</p>
                <h2 className="contact-heading mt-3">{action}</h2>
                <p className="mt-3 text-muted">{description}</p>
                <span className="contact-channel-action">Visit {label}<span className="contact-channel-line" aria-hidden="true" /></span>
              </a>
            ))}
          </div>
        </div>

        <section className="contact-brief" aria-labelledby="contact-brief-title" data-reveal="0">
          <h2 id="contact-brief-title" className="contact-heading">What’s on your mind?</h2>
          <div>
            <p className="text-muted">A little context helps me understand where I can contribute. When you reach out, feel free to include:</p>
            <ul className="contact-brief-list">
              <li>What you’re working on and the problem you want to solve.</li>
              <li>The role or collaboration you have in mind.</li>
              <li>Your timeline and the best way to get back to you.</li>
            </ul>
          </div>
        </section>
      </div>
    </PageMotion>
  )
}
