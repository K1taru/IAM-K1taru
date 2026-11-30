import { person } from '@content/profile'
import { ContactPage } from '@/features/contact/contact-page'
import { pageMetadata } from '@/lib/site'

export const metadata = pageMetadata('/contact/', 'Contact', `Get in touch with ${person.name} about software engineering, applied machine learning, and data science projects or roles.`)

export default ContactPage
