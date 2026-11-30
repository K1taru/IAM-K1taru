import Image from 'next/image'
import Link from 'next/link'
import { Fragment } from 'react'
import { about } from '@content/about'
import { credentialGroups } from '@content/certifications'
import { person, profile } from '@content/profile'
import { capabilities } from '@content/skills'
import { ContactLinks } from '@/components/contact-links'
import { DirectionIcon } from '@/components/direction-icon'
import { PageMotion } from '@/components/page-motion'
import { SkillList } from '@/components/skill-list'
import { getCertificateImage } from '@/features/certifications/certificate-image'
import { CertificationCarousel } from '@/features/certifications/certification-carousel'
import { ProjectExplorer } from '@/features/projects/explorer/project-explorer'
import { getProjects } from '@/features/projects/project-content'
import { projectsPath } from '@/features/projects/project-paths'
import './home.css'

export function HomePage() {
  const nameParts = person.name.split(/\s+/)
  const lastName = nameParts.pop()
  const projects = getProjects()
  const credentials = credentialGroups.flatMap((group) => group.credentials).map((credential) => ({
    ...credential,
    file: getCertificateImage(credential.slug),
  }))

  return (
    <PageMotion>
      <section id="home" className="home-hero" aria-labelledby="home-title">
        <div className="home-intro">
          <h1 id="home-title" className="page-title home-title">
            <span className="home-greeting">Hello, I’m</span>{' '}
            {nameParts.map((part, index) => (
              <Fragment key={index}>
                <span className="home-name-line">
                  <span className="home-name-word" style={{ animationDelay: `${90 + index * 85}ms` }}>{part}</span>
                </span>{' '}
              </Fragment>
            ))}
            <span className="home-name-line">
              <span className="home-name-word home-name-accent" style={{ animationDelay: `${90 + nameParts.length * 85}ms` }}>{lastName}.</span>
            </span>
          </h1>
          <p className="page-lede">{person.positioning}</p>
          <div className="home-actions">
            <Link href="#projects" className="button button-primary">
              View my work <DirectionIcon direction="down" />
            </Link>
            <Link href="/contact/" className="button">Contact me</Link>
          </div>
        </div>

        <figure className="home-portrait">
          <div className="portrait-grid monitor-grid" aria-hidden="true" />
          <div className="portrait-reticle" aria-hidden="true"><span /></div>
          <div className="portrait-orbit portrait-orbit-outer" aria-hidden="true" />
          <div className="portrait-orbit portrait-orbit-inner" aria-hidden="true" />
          <div className="portrait-signal" aria-hidden="true" />
          <div className="portrait-board">
            <div className="portrait-window">
              <Image
                src={profile.portrait.src}
                alt={profile.portrait.alt}
                width={profile.portrait.width}
                height={profile.portrait.height}
                unoptimized
                preload
                className="portrait-image"
              />
            </div>
          </div>
        </figure>
      </section>

      <div className="overview-sections">
        <section id="about" className="home-section home-about" aria-labelledby="home-about-title" data-reveal="0">
          <div className="home-about-heading">
            <p className="panel-label">The person behind the projects</p>
            <h2 className="section-title" id="home-about-title"><Link href="/about/">About</Link></h2>
            <p>{about.intro}</p>
            <Link className="text-link" href="/about/">More about me <DirectionIcon /></Link>
          </div>
          <div className="home-about-story panel-frame">
            <p className="panel-label">Profile / 01</p>
            {about.homeOverview.map((paragraph, index) => <p key={paragraph} className={index === 0 ? 'home-about-lead' : undefined}>{paragraph}</p>)}
            <div className="home-about-details" aria-label="At a glance">
              <div><span>Based in</span><strong>{person.location}</strong></div>
              <div><span>Studying</span><strong>Computer engineering · Data science</strong></div>
              <div><span>Interests</span><strong>Computer vision · Edge AI · Robotics</strong></div>
            </div>
          </div>
        </section>

        <section id="skills" className="home-section" aria-labelledby="home-skills-title">
          <header className="home-skills-heading" data-reveal="0">
            <div>
              <p className="panel-label">What I work with</p>
              <h2 className="section-title" id="home-skills-title"><Link href="/about/#tools">Skills</Link></h2>
            </div>
            <p>From application interfaces to machine learning and hardware deployment.</p>
          </header>
          <ul className="skill-previews">
            {capabilities.map(({ label, description, skills }, index) => (
              <li key={label} className="skill-preview-card panel-frame panel-pad" data-reveal={index + 1}>
                <span className="panel-label" aria-hidden="true">0{index + 1} / 0{capabilities.length}</span>
                <h3>{label}</h3>
                <p>{description}</p>
                <SkillList skills={skills} label={label} />
              </li>
            ))}
          </ul>
          <Link className="text-link" href="/about/#tools">See all skills and tools <DirectionIcon /></Link>
        </section>

        <section id="projects" className="home-section" aria-labelledby="home-projects-title" data-reveal="0">
          <header className="home-work-intro">
            <p className="panel-label">Selected work</p>
            <h2 className="section-title" id="home-projects-title"><Link href={projectsPath} id="project-map">Projects</Link></h2>
          </header>
          <ProjectExplorer projects={projects.map(({ slug, title, year, summary, role, preview, model }) => ({
            slug, title, year, summary, role, preview, model,
          }))} />
          <Link className="text-link" href={projectsPath}>Browse all projects <DirectionIcon /></Link>
        </section>

        <section id="certifications" className="home-section" aria-labelledby="home-certifications-title">
          <div data-reveal="0">
            <h2 className="section-title" id="home-certifications-title"><Link href="/certifications/">Certifications</Link></h2>
            <p className="overview-note">My collection includes networking coursework, language proficiency, and recognition for academics and student leadership.</p>
          </div>
          <CertificationCarousel credentials={credentials} />
          <Link className="text-link" href="/certifications/">View all certifications <DirectionIcon /></Link>
        </section>

        <section id="contact" className="home-section" aria-labelledby="home-contact-title" data-reveal="0">
          <div className="home-contact">
            <div>
              <p className="panel-label">Contact</p>
              <h2 className="section-title" id="home-contact-title">Let’s talk.</h2>
              <p className="home-contact-copy">Get in touch about projects or roles in software engineering, applied machine learning, or data science.</p>
            </div>
            <ContactLinks includeEmail />
          </div>
        </section>
      </div>
    </PageMotion>
  )
}
